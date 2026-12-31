// Which folder is open, what it holds, and the two dialogs that change it.

import { request, sendJson } from "./api.js";
import { $, button, showMessage } from "./ui.js";

const TOP = { id: null, name: "My files" };

// The address remembers the open folder, so reload, Back and bookmarks work.
export function openFolderId() {
  return new URLSearchParams(location.hash.slice(1)).get("folder");
}

export function openFolder(id) {
  location.hash = id ? `folder=${id}` : "";
}

export function listPath(kind, folderId, cursor) {
  const query = new URLSearchParams();
  if (folderId) query.set(kind === "folders" ? "parent_id" : "folder_id", folderId);
  if (cursor) query.set("cursor", cursor);
  return `/api/${kind}?${query}`;
}

// From the top level down to one folder. Null when the server cannot say.
async function pathTo(folderId) {
  if (!folderId) return [TOP];
  const response = await fetch(`/api/folders/${folderId}/path`).catch(() => null);
  return response?.ok ? [TOP, ...(await response.json())] : null;
}

export async function drawPath(folderId) {
  const path = (await pathTo(folderId)) ?? [TOP, { id: folderId, name: "Unknown folder" }];
  if (folderId !== openFolderId()) return; // A newer click is already on its way.
  $("folder-path").replaceChildren(
    ...path.map((folder, index) => {
      const item = document.createElement("li");
      const last = index === path.length - 1;
      const step = button(folder.name, () => openFolder(folder.id));
      if (last) step.setAttribute("aria-current", "page");
      item.append(step);
      return item;
    }),
  );
  $("upload-target").textContent = path.at(-1).name;
}

// Asks for a name. Resolves with the text, or with null when the user cancels.
export function askName(title, current = "") {
  $("name-title").textContent = title;
  $("name-input").value = current;
  $("name-dialog").returnValue = "";
  $("name-dialog").showModal();
  $("name-input").select();
  return new Promise((resolve) => {
    $("name-dialog").onclose = () =>
      resolve($("name-dialog").returnValue === "save" ? $("name-input").value : null);
  });
}

// Walks through the folders. Resolves with a folder, or with null after Cancel.
export function askFolder(title) {
  let chosen = null;

  async function show(folder) {
    chosen = null;
    $("move-confirm").disabled = true;
    const [path, response] = await Promise.all([
      pathTo(folder.id),
      fetch(listPath("folders", folder.id)).catch(() => null),
    ]);
    if (!path || !response?.ok) {
      $("move-place").textContent = "The folders are unavailable right now.";
      $("move-rows").replaceChildren();
      return;
    }
    chosen = folder;
    $("move-confirm").disabled = false;
    $("move-place").textContent = path.map((step) => step.name).join(" / ");
    const rows = (await response.json()).map((child) => button(child.name, () => show(child)));
    if (path.length > 1) rows.unshift(button("Up one level", () => show(path.at(-2))));
    $("move-rows").replaceChildren(...rows);
  }

  $("move-title").textContent = title;
  $("move-dialog").returnValue = "";
  $("move-dialog").showModal();
  show(TOP);
  return new Promise((resolve) => {
    $("move-dialog").onclose = () =>
      resolve($("move-dialog").returnValue === "move" ? chosen : null);
  });
}

// Runs one change, says what happened, and always redraws the list.
async function change(action, done, refresh) {
  try {
    await action();
    showMessage(done, "good");
  } catch (error) {
    showMessage(error.message, "bad");
  }
  await refresh();
}

export async function createFolder(refresh) {
  const name = await askName("New folder");
  if (name === null) return;
  const parent_id = openFolderId();
  await change(
    () => sendJson("POST", "/api/folders", { name, parent_id }),
    `Created the folder ${name.trim()}.`,
    refresh,
  );
}

export async function rename(kind, item, currentName, refresh) {
  const name = await askName(`Rename ${currentName}`, currentName);
  if (name === null) return;
  await change(
    () => sendJson("PATCH", `/api/${kind}/${item.id}`, { name }),
    `Renamed ${currentName} to ${name.trim()}.`,
    refresh,
  );
}

export async function move(kind, item, currentName, refresh) {
  const target = await askFolder(`Move ${currentName} to`);
  if (!target) return;
  const field = kind === "folders" ? "parent_id" : "folder_id";
  await change(
    () => sendJson("PATCH", `/api/${kind}/${item.id}`, { [field]: target.id }),
    `Moved ${currentName} to ${target.name}.`,
    refresh,
  );
}

export async function deleteFolder(folder, refresh) {
  await change(
    () => request("DELETE", `/api/folders/${folder.id}`),
    `Deleted the empty folder ${folder.name}.`,
    refresh,
  );
}
