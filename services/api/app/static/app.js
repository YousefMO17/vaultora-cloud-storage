import { request, sha256 } from "./api.js";
import { refreshConflicts } from "./conflicts.js";
import {
  createFolder, deleteFolder, drawPath, listPath, move, openFolder, openFolderId, rename,
} from "./folders.js";
import { showTrash, showVersions, trashFile } from "./history.js";
import { finishUpload, isSameFile, sendMissingParts, startUpload } from "./transfer.js";
import { $, button, readableSize, showMessage } from "./ui.js";

const LARGE_FROM = 8 * 1024 * 1024; // Bigger files are sent in parts.
const VERIFY_LIMIT = 64 * 1024 * 1024; // The browser hashes a whole file in memory.

// The one large upload this page is sending now, or null.
let active = null;
// The last list the server sent. It keeps the Resume button alive during an outage.
let knownUploads = [];
// The files in the list on the screen, by name. An upload says which of them it replaces.
let shownFiles = new Map();

// "id:version" of the file the user can see, or "new". The server compares it with what it has.
function baseOf(name, folderId) {
  const shown = shownFiles.get(name);
  // The list of the previous folder may still be on the screen while the next one loads.
  return shown?.folder_id === folderId ? `${shown.id}:${shown.version}` : "new";
}

function fileRow(file) {
  shownFiles.set(file.original_name, file);
  const row = document.createElement("tr");
  const hash = document.createElement("code");
  hash.textContent = `${file.sha256.slice(0, 12)}…`;
  hash.title = file.sha256;

  const download = document.createElement("a");
  download.className = "button";
  download.href = `/api/files/${file.id}/content`;
  download.textContent = "Download";

  const changed = new Date(file.changed_at).toLocaleString("en-GB");
  for (const content of [file.original_name, readableSize(file.size_bytes), hash, changed]) {
    row.insertCell().append(content);
  }
  row.insertCell().append(
    download,
    button("Verify", () => verifyFile(file)),
    button("Rename", () => rename("files", file, file.original_name, refreshFiles)),
    button("Move", () => move("files", file, file.original_name, refreshFiles)),
    button(`Version ${file.version}`, () => showVersions(file, refreshFiles)),
    button("Delete", () => trashFile(file, refreshFiles)),
  );
  return row;
}

function folderRow(folder) {
  const row = document.createElement("tr");
  row.className = "folder";
  const open = button(folder.name, () => openFolder(folder.id));
  open.setAttribute("aria-label", `Open folder ${folder.name}`);
  const added = new Date(folder.created_at).toLocaleString("en-GB");
  for (const content of [open, "Folder", "", added]) row.insertCell().append(content);
  row.insertCell().append(
    button("Rename", () => rename("folders", folder, folder.name, refreshFiles)),
    button("Move", () => move("folders", folder, folder.name, refreshFiles)),
    button("Delete", () => deleteFolder(folder, refreshFiles)),
  );
  return row;
}

// Reads one page quietly: "Last request" should keep showing the user's action.
async function readPage(kind, folderId, cursor) {
  const response = await fetch(listPath(kind, folderId, cursor)).catch(() => null);
  if (!response?.ok) return { status: response?.status ?? 0 };
  return { items: await response.json(), next: response.headers.get("X-Next-Cursor") };
}

// The page keeps no copy, so it only needs to know THAT something changed, not what.
let changesCursor = "now";
let shownPages = 1;

async function noticeChanges() {
  const response = await fetch(`/api/changes?limit=1&cursor=${changesCursor}`).catch(() => null);
  if (response?.status === 410) changesCursor = "now"; // The vault was restored from a backup.
  if (!response?.ok) return;
  const found = await response.json();
  const news = found.items.length > 0;
  if (news && document.querySelector("dialog[open]")) return; // Ask again when it is closed.
  // One change is enough to redraw everything. The next question starts behind the last one.
  changesCursor = news && found.more ? "now" : found.cursor;
  if (!news) return;
  if (shownPages === 1) await refreshFiles();
  else {
    await refreshConflicts(refreshFiles);
    showMessage("This list has changed. Reload the page to see it.");
  }
}

// One "Show more" button per list. It adds the next page below the rows already there.
function offerMore(kind, folderId, cursor) {
  const more = $(`more-${kind}`);
  more.hidden = !cursor;
  more.onclick = async () => {
    more.disabled = true;
    const page = await readPage(kind, folderId, cursor);
    more.disabled = false;
    if (folderId !== openFolderId()) return;
    if (!page.items) return showMessage("The next page is unavailable right now.", "bad");
    $(`${kind.slice(0, -1)}-rows`).append(...page.items.map(ROW[kind]));
    shownPages += 1;
    offerMore(kind, folderId, page.next);
  };
}

const ROW = { files: fileRow, folders: folderRow };

async function refreshFiles() {
  const folderId = openFolderId();
  const [folders, files] = await Promise.all([
    readPage("folders", folderId), readPage("files", folderId), drawPath(folderId),
    refreshConflicts(refreshFiles),
  ]);
  if (folderId !== openFolderId()) return; // The user moved on while this was loading.
  const known = Boolean(folders.items && files.items);
  $("folder-rows").replaceChildren(...(folders.items ?? []).map(folderRow));
  shownFiles = new Map();
  $("file-rows").replaceChildren(...(files.items ?? []).map(fileRow));
  shownPages = 1;
  offerMore("folders", folderId, folders.next);
  offerMore("files", folderId, files.next);
  const count = (folders.items?.length ?? 0) + (files.items?.length ?? 0);
  $("files").hidden = count === 0;
  // "Could not read the list", "no such folder" and "the list is empty" are different facts.
  if (known) $("files-note").textContent = "No files yet. Upload one to start.";
  else if ([404, 422].includes(files.status)) $("files-note").textContent = "This folder does not exist.";
  else $("files-note").textContent = "The file list is unavailable right now. Try again shortly.";
  $("files-note").hidden = known && count > 0;
}

// The cookie is a label for a local test, not a login. Any visitor can change it.
async function refreshOwners() {
  const response = await fetch("/api/owners").catch(() => null);
  if (!response?.ok) return;
  const { current, owners } = await response.json();
  $("owner").replaceChildren(...owners.map((name) => new Option(name, name, false, name === current)));
}

function switchOwner() {
  document.cookie = `vaultora_owner=${$("owner").value}; path=/; samesite=strict`;
  location.hash = "";
  location.reload();
}

async function refreshHealth() {
  const ready = await fetch("/health/ready").then((r) => r.ok, () => false);
  $("health").textContent = ready ? "Storage ready" : "Storage unavailable";
  $("health").dataset.state = ready ? "good" : "bad";
}

async function uploadSmall(file, folderId, base) {
  const form = new FormData();
  form.append("file", file);
  const localHash = await sha256(file);
  const path = new URL(listPath("files", folderId), location.href);
  path.searchParams.set("base", base);
  path.searchParams.set("device", "browser");
  const stored = await (await request("POST", path.pathname + path.search, { body: form })).json();
  if (stored.sha256 !== localHash) throw new Error("The server received different bytes.");
  if (stored.conflict_of) return showKeptApart(file, stored);
  shownFiles.set(stored.original_name, stored); // Before the list is drawn again.
  showMessage(`Uploaded ${stored.original_name}${asVersion(stored)}: ${stored.size_bytes} bytes, SHA-256 matches.`, "good");
}

// Somebody was faster, or the file is on a page of the list that was not opened.
function showKeptApart(file, stored) {
  showMessage(
    `Vaultora has a ${file.name} that this page had not shown. Nothing was replaced: yours is kept as "${stored.original_name}". Please choose below.`,
    "note",
  );
}

// The same name in the same folder is not a second file. Say so, or it looks like a loss.
function asVersion(stored) {
  return stored.version > 1 ? ` as version ${stored.version}` : "";
}

async function uploadLarge(file, upload) {
  const alreadyStored = upload.parts.length;
  active = { id: upload.id, controller: new AbortController() };
  const { signal } = active.controller;
  $("progress-area").hidden = false;
  await refreshUploads();
  try {
    const sentBytes = await sendMissingParts(file, upload, {
      signal,
      onProgress(storedBytes) {
        $("progress").value = storedBytes / file.size;
        $("progress-text").textContent = `${readableSize(storedBytes)} of ${readableSize(file.size)} stored`;
      },
    });
    showMessage(`All parts arrived. Checking the stored bytes of ${file.name}…`, "");
    const stored = await finishUpload(upload, signal);
    if (stored.conflict_of) return showKeptApart(file, stored);
    shownFiles.set(stored.original_name, stored);
    showMessage(
      `Uploaded ${file.name}${asVersion(stored)}: ${upload.part_count} parts verified, ${alreadyStored} already stored, ` +
        `${sentBytes} bytes sent now.`,
      "good",
    );
  } catch (error) {
    if (signal.aborted) {
      if (signal.reason === "pause") showMessage(`Paused ${file.name}. Stored parts are kept.`, "");
      return;
    }
    throw error;
  } finally {
    active = null;
    $("progress-area").hidden = true;
  }
}

// Runs one upload from start to end, and always leaves the page usable.
async function runUpload(file, send) {
  $("upload-button").disabled = true;
  showMessage(`Uploading ${file.name}…`, "");
  try {
    await send();
    $("upload-form").reset();
  } catch (error) {
    showMessage(`Upload failed. ${error.message}`, "bad");
  } finally {
    $("upload-button").disabled = false;
    await Promise.all([refreshFiles(), refreshUploads(), refreshHealth()]);
  }
}

function submitUpload(event) {
  event.preventDefault();
  const file = $("file-input").files[0];
  const folderId = openFolderId(); // Browsing on during the upload does not redirect it.
  const base = baseOf(file.name, folderId);
  return runUpload(file, async () => {
    if (file.size <= LARGE_FROM) return uploadSmall(file, folderId, base);
    return uploadLarge(file, await startUpload(file, folderId, base));
  });
}

// A web page cannot reopen a file by itself after a reload. The user picks it again.
function chooseFileToResume(upload) {
  $("resume-input").onchange = () => {
    const file = $("resume-input").files[0];
    $("resume-input").value = "";
    if (file) runUpload(file, () => resumeUpload(file, upload.id));
  };
  $("resume-input").click();
}

async function resumeUpload(file, uploadId) {
  const upload = await (await request("GET", `/api/uploads/${uploadId}`)).json();
  if (!(await isSameFile(file, upload))) {
    throw new Error(`This is not the same file as ${upload.original_name}. Nothing was sent.`);
  }
  await uploadLarge(file, upload);
}

async function cancelUpload(upload) {
  if (active?.id === upload.id) active.controller.abort("cancel");
  try {
    await request("DELETE", `/api/uploads/${upload.id}`);
    showMessage(`Cancelled ${upload.original_name}. Its stored parts were removed.`, "");
  } catch (error) {
    showMessage(`Could not cancel ${upload.original_name}. ${error.message}`, "bad");
  }
  await refreshUploads();
}

function uploadRow(upload, fresh) {
  const sending = active?.id === upload.id;
  const row = document.createElement("li");
  const text = document.createElement("span");
  const stored = fresh ? `${upload.parts.length} of ${upload.part_count} parts stored` : "waiting for the server";
  const state = sending ? "sending now" : stored;
  text.textContent = `${upload.original_name} (${readableSize(upload.size_bytes)}): ${state}`;

  const resume = button("Resume", () => chooseFileToResume(upload));
  resume.disabled = active !== null;
  row.append(text, resume, button("Cancel upload", () => cancelUpload(upload)));
  return row;
}

async function refreshUploads() {
  const response = await fetch("/api/uploads").catch(() => null);
  const fresh = Boolean(response?.ok);
  if (fresh) knownUploads = await response.json();
  $("upload-rows").replaceChildren(...knownUploads.map((upload) => uploadRow(upload, fresh)));
  $("uploads").hidden = knownUploads.length === 0;
}

async function verifyFile(file) {
  if (file.size_bytes > VERIFY_LIMIT) {
    showMessage(`${file.original_name} is too large to check in the page. Download it and compare Get-FileHash with ${file.sha256}`, "");
    return;
  }
  showMessage(`Checking ${file.original_name}…`, "");
  try {
    const blob = await (await request("GET", `/api/files/${file.id}/content`)).blob();
    const matches = (await sha256(blob)) === file.sha256;
    showMessage(
      matches
        ? `Verified ${file.original_name}: ${blob.size} bytes, identical to the upload.`
        : `${file.original_name} does not match its recorded SHA-256.`,
      matches ? "good" : "bad",
    );
  } catch (error) {
    showMessage(`Could not verify ${file.original_name}. ${error.message}`, "bad");
  }
  await refreshHealth();
}

$("upload-form").addEventListener("submit", submitUpload);
$("pause-button").addEventListener("click", () => active?.controller.abort("pause"));
$("new-folder").addEventListener("click", () => createFolder(refreshFiles));
$("open-trash").addEventListener("click", () => showTrash(refreshFiles));
$("owner").addEventListener("change", switchOwner);
addEventListener("hashchange", refreshFiles);
refreshOwners();
refreshHealth();
refreshFiles();
refreshUploads();
noticeChanges();
setInterval(noticeChanges, 3000);
