// The versions of one file, and the trash. Both are dialogs with a list inside.

import { ApiError, request, sendJson } from "./api.js";
import { askName } from "./folders.js";
import { $, askYes, button, readableSize, showMessage } from "./ui.js";

const when = (time) => new Date(time).toLocaleString("en-GB");

function line(text, ...actions) {
  const item = document.createElement("li");
  const label = document.createElement("span");
  label.textContent = text;
  item.append(label, ...actions);
  return item;
}

// Fills a list page by page. `draw` turns one item into one line.
async function fill(name, path, draw, empty) {
  const [rows, more, note] = [$(`${name}-rows`), $(`${name}-more`), $(`${name}-note`)];
  async function load(cursor) {
    const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
    const response = await fetch(path + query).catch(() => null);
    note.textContent = response?.ok ? "" : "The list is unavailable right now.";
    if (!response?.ok) return;
    rows.append(...(await response.json()).map(draw));
    if (rows.children.length === 0) note.textContent = empty;
    const next = response.headers.get("X-Next-Cursor");
    more.hidden = !next;
    more.onclick = () => load(next);
  }
  rows.replaceChildren();
  more.hidden = true;
  await load();
}

// Runs one change from inside a dialog and shows the outcome on the page behind it.
export async function change(dialog, action, refresh) {
  try {
    showMessage(await action(), "good");
  } catch (error) {
    showMessage(error.message, "bad");
  }
  $(dialog).close();
  await refresh();
}

export async function showVersions(file, refresh) {
  $("versions-title").textContent = `Versions of ${file.original_name}`;
  $("versions-dialog").showModal();
  await fill("versions", `/api/files/${file.id}/versions`, (version) => {
    const current = version.replaced_at === null;
    const origin = version.restored_from ? `, restored from version ${version.restored_from}` : "";
    const download = document.createElement("a");
    download.className = "button";
    download.href = `/api/files/${file.id}/content?version=${version.number}`;
    download.textContent = "Download";
    download.setAttribute("aria-label", `Download version ${version.number}`);
    const restore = button("Restore", () => change("versions-dialog", async () => {
      const path = `/api/files/${file.id}/versions/${version.number}/restore`;
      const now = await (await request("POST", path)).json();
      return `${file.original_name} has the content of version ${version.number} again, as version ${now.version}.`;
    }, refresh));
    restore.setAttribute("aria-label", `Restore version ${version.number}`);
    const state = current ? " (current)" : "";
    const text = `Version ${version.number}${state}: ${readableSize(version.size_bytes)}, ${when(version.created_at)}${origin}`;
    return line(text, download, ...(current ? [] : [restore]));
  }, "");
}

export async function trashFile(file, refresh) {
  try {
    // Only the version on the screen. A newer one has work in it that nobody here has seen.
    await request("DELETE", `/api/files/${file.id}?version=${file.version}`);
    showMessage(`Moved ${file.original_name} to the trash.`, "good");
  } catch (error) {
    showMessage(error.message, "bad");
  }
  await refresh();
}

export async function showTrash(refresh) {
  $("trash-dialog").showModal();
  await fill("trash", "/api/trash", (file) => {
    const place = ["My files", ...file.path].join(" / ");
    const text = `${file.original_name}, ${readableSize(file.size_bytes)}, from ${place}. Kept until ${when(file.expires_at)}`;
    const restore = button("Restore", () =>
      change("trash-dialog", () => restoreFile(file, place), refresh));
    restore.setAttribute("aria-label", `Restore ${file.original_name}`);
    const forget = button("Delete forever", async () => {
      const sure = await askYes(
        `Delete ${file.original_name} forever?`,
        "All its versions are removed too. Vaultora cannot bring them back.",
        "Delete forever",
      );
      if (!sure) return;
      await change("trash-dialog", async () => {
        await request("DELETE", `/api/trash/${file.id}`);
        return `Deleted ${file.original_name} for good.`;
      }, refresh);
    });
    forget.setAttribute("aria-label", `Delete ${file.original_name} forever`);
    return line(text, restore, forget);
  }, "The trash is empty.");
}

// Another file may have taken the name since. Then the user picks a new one.
async function restoreFile(file, place) {
  let name = null;
  for (;;) {
    try {
      const back = await sendJson("POST", `/api/trash/${file.id}/restore`, { name });
      return `Restored ${back.original_name} to ${place}.`;
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== "name_taken") throw error;
      const wanted = name ?? file.original_name;
      name = await askName(`${wanted} exists there already. New name`, wanted);
      if (name === null) return `${file.original_name} stays in the trash.`;
    }
  }
}
