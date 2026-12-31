// Two versions of one file that were made from the same one. The page shows both and asks.

import { sendJson } from "./api.js";
import { change } from "./history.js";
import { $, button, readableSize } from "./ui.js";

const PREVIEW_LIMIT = 64 * 1024; // Larger files are compared in their own program.

const from = (conflict) => conflict.device || "another place";

export async function refreshConflicts(refresh) {
  const response = await fetch("/api/conflicts").catch(() => null);
  if (!response?.ok) return; // Keep what is shown. The file list reports the outage.
  const conflicts = await response.json();
  $("conflict-rows").replaceChildren(...conflicts.map((conflict) => {
    const row = document.createElement("li");
    const text = document.createElement("span");
    text.textContent = `${conflict.original.original_name} was also changed on ${from(conflict)}.`;
    const compare = button("Compare", () => showConflict(conflict, refresh));
    compare.setAttribute("aria-label", `Compare the versions of ${conflict.original.original_name}`);
    row.append(text, compare);
    return row;
  }));
  $("conflicts").hidden = conflicts.length === 0;
}

// The text of a small file, or null when it is not text.
async function readText(file) {
  if (file.size_bytes > PREVIEW_LIMIT) return null;
  const path = `/api/files/${file.id}/content?version=${file.version}`;
  const response = await fetch(path).catch(() => null);
  if (!response?.ok) return null;
  try {
    const text = new TextDecoder("utf-8", { fatal: true }).decode(await response.arrayBuffer());
    return text.includes("\0") ? null : text;
  } catch {
    return null;
  }
}

// Marks the lines that the other side does not have. textContent: a file may contain HTML.
function drawText(target, text, others) {
  const known = new Set(others?.split(/\r?\n/));
  target.replaceChildren(...(text?.split(/\r?\n/) ?? ["No preview. Download it to compare."]).map((line) => {
    const row = document.createElement(text !== null && others !== null && !known.has(line) ? "mark" : "span");
    row.textContent = `${line}\n`;
    return row;
  }));
}

function drawSide(side, file) {
  const when = new Date(file.changed_at).toLocaleString("en-GB");
  $(`${side}-name`).textContent = file.original_name;
  $(`${side}-facts`).textContent = `Version ${file.version}, ${readableSize(file.size_bytes)}, ${when}`;
  $(`${side}-download`).href = `/api/files/${file.id}/content?version=${file.version}`;
  $(`${side}-text`).textContent = "Loading…";
}

async function showConflict(conflict, refresh) {
  const { original, other } = conflict;
  const started = conflict.base_version
    ? `Both were made from version ${conflict.base_version}.`
    : "Both were added as new files with the same name.";
  $("conflict-title").textContent = `Two versions of ${original.original_name}`;
  $("conflict-text").textContent = `${started} The second one was sent by ${from(conflict)}.`;
  drawSide("original", original);
  drawSide("other", other);

  const decide = (keep, done) => () => change("conflict-dialog", async () => {
    await sendJson("POST", `/api/conflicts/${conflict.id}/resolve`, {
      keep,
      // What this dialog has shown. If a newer version exists by now, the server refuses.
      original_version: original.version,
      other_version: other.version,
    });
    return done;
  }, refresh);
  const name = original.original_name;
  $("keep-original").onclick = decide("original", `Kept ${name} as it is. The other one is in the trash.`);
  $("keep-other").onclick = decide("other", `${name} has the other content now, as version ${original.version + 1}. The version before it is in its history.`);
  $("keep-both").onclick = decide("both", `Kept both: ${name} and ${other.original_name}.`);

  $("conflict-dialog").showModal();
  const [first, second] = await Promise.all([readText(original), readText(other)]);
  drawText($("original-text"), first, second);
  drawText($("other-text"), second, first);
}
