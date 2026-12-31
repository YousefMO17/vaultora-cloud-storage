import { $, readableSize, request, sha256 } from "./api.js";
import { finishUpload, isSameFile, sendMissingParts, startUpload } from "./transfer.js";

const LARGE_FROM = 8 * 1024 * 1024; // Bigger files are sent in parts.
const VERIFY_LIMIT = 64 * 1024 * 1024; // The browser hashes a whole file in memory.

// The one large upload this page is sending now, or null.
let active = null;
// The last list the server sent. It keeps the Resume button alive during an outage.
let knownUploads = [];

function showMessage(text, state) {
  $("message").textContent = text;
  $("message").dataset.state = state;
}

function fileRow(file) {
  const row = document.createElement("tr");
  const hash = document.createElement("code");
  hash.textContent = `${file.sha256.slice(0, 12)}…`;
  hash.title = file.sha256;

  const download = document.createElement("a");
  download.className = "button";
  download.href = `/api/files/${file.id}/content`;
  download.textContent = "Download";

  const verify = document.createElement("button");
  verify.type = "button";
  verify.textContent = "Verify";
  verify.addEventListener("click", () => verifyFile(file));

  const added = new Date(file.created_at).toLocaleString("en-GB");
  for (const content of [file.original_name, readableSize(file.size_bytes), hash, added]) {
    row.insertCell().append(content);
  }
  row.insertCell().append(download, verify);
  return row;
}

async function refreshFiles() {
  // Read the list quietly: "Last request" should keep showing the user's action.
  const response = await fetch("/api/files").catch(() => null);
  const files = response?.ok ? await response.json() : null;
  $("file-rows").replaceChildren(...(files ?? []).map(fileRow));
  $("files").hidden = !files?.length;
  // "Could not read the list" and "the list is empty" are different facts.
  $("files-note").textContent = files
    ? "No files yet. Upload one to start."
    : "The file list is unavailable right now. Try again shortly.";
  $("files-note").hidden = Boolean(files?.length);
}

async function refreshHealth() {
  const ready = await fetch("/health/ready").then((r) => r.ok, () => false);
  $("health").textContent = ready ? "Storage ready" : "Storage unavailable";
  $("health").dataset.state = ready ? "good" : "bad";
}

async function uploadSmall(file) {
  const form = new FormData();
  form.append("file", file);
  const localHash = await sha256(file);
  const stored = await (await request("POST", "/api/files", { body: form })).json();
  if (stored.sha256 !== localHash) throw new Error("The server received different bytes.");
  showMessage(`Uploaded ${stored.original_name}: ${stored.size_bytes} bytes, SHA-256 matches.`, "good");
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
    await finishUpload(upload, signal);
    showMessage(
      `Uploaded ${file.name}: ${upload.part_count} parts verified, ${alreadyStored} already stored, ` +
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
  return runUpload(file, async () => {
    if (file.size <= LARGE_FROM) return uploadSmall(file);
    return uploadLarge(file, await startUpload(file));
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

  const resume = document.createElement("button");
  resume.type = "button";
  resume.textContent = "Resume";
  resume.disabled = active !== null;
  resume.addEventListener("click", () => chooseFileToResume(upload));

  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = "Cancel upload";
  cancel.addEventListener("click", () => cancelUpload(upload));

  row.append(text, resume, cancel);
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
refreshHealth();
refreshFiles();
refreshUploads();
