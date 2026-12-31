// Sending one large file in parts, and continuing where an earlier attempt stopped.

import { ApiError, request, sha256 } from "./api.js";

const LANES = 3; // Parts on the way at the same time.
const ATTEMPTS = 4;

function wait(ms, signal) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(signal.reason);
    }, { once: true });
  });
}

// A lost connection, a busy server or a damaged part may work next time.
// Anything else (cancelled, wrong size) will fail again in the same way.
function worthRetrying(error) {
  if (error instanceof ApiError) return [408, 503].includes(error.status) || error.code === "part_damaged";
  return error instanceof TypeError; // What fetch throws when the network fails.
}

async function withRetries(action, signal) {
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await action();
    } catch (error) {
      if (signal.aborted || attempt === ATTEMPTS || !worthRetrying(error)) throw error;
      await wait(500 * 2 ** attempt, signal); // 1 s, 2 s, 4 s
    }
  }
}

function partOf(file, upload, number) {
  const start = (number - 1) * upload.part_bytes;
  return file.slice(start, start + upload.part_bytes); // slice() copies nothing yet
}

export async function startUpload(file) {
  const body = JSON.stringify({ name: file.name, size_bytes: file.size, content_type: file.type });
  const headers = { "Content-Type": "application/json" };
  return (await request("POST", "/api/uploads", { body, headers })).json();
}

// The name and size can match by accident. The hashes of stored parts cannot.
export async function isSameFile(file, upload) {
  if (file.size !== upload.size_bytes) return false;
  for (const part of upload.parts) {
    if ((await sha256(partOf(file, upload, part.number))) !== part.sha256) return false;
  }
  return true;
}

export async function sendMissingParts(file, upload, { signal, onProgress }) {
  const arrived = new Set(upload.parts.map((part) => part.number));
  const waiting = [];
  for (let number = 1; number <= upload.part_count; number += 1) {
    if (!arrived.has(number)) waiting.push(number);
  }
  let storedBytes = upload.parts.reduce((sum, part) => sum + part.size_bytes, 0);
  let sentBytes = 0;
  onProgress(storedBytes);

  const stop = new AbortController(); // One lane failed: stop the others too.
  const either = AbortSignal.any([signal, stop.signal]);

  async function lane() {
    while (waiting.length > 0) {
      const number = waiting.shift();
      const blob = partOf(file, upload, number);
      const headers = { "X-Part-SHA256": await sha256(blob) };
      const path = `/api/uploads/${upload.id}/parts/${number}`;
      await withRetries(() => request("PUT", path, { body: blob, headers, signal: either }), either);
      storedBytes += blob.size;
      sentBytes += blob.size;
      onProgress(storedBytes);
    }
  }

  try {
    await Promise.all(Array.from({ length: LANES }, lane));
  } catch (error) {
    stop.abort();
    throw error;
  }
  return sentBytes;
}

export async function finishUpload(upload, signal) {
  // Safe to repeat: the server returns the same file if it already finished.
  const path = `/api/uploads/${upload.id}/complete`;
  return (await withRetries(() => request("POST", path, { signal }), signal)).json();
}
