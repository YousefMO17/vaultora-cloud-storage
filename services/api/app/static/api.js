// Talking to the API: one place that sends requests and understands its errors.

export const $ = (id) => document.getElementById(id);

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

// Every call the user causes goes through here, so the page can show its request id.
export async function request(method, path, { body, headers, signal } = {}) {
  const response = await fetch(path, { method, body, headers, signal }).catch((error) => {
    // fetch throws a TypeError when no answer came at all. A pause is not a TypeError.
    throw error instanceof TypeError ? new ApiError("The server cannot be reached.", 0) : error;
  });
  $("trace-request").textContent = `${method} ${path}`;
  $("trace-status").textContent = response.status;
  $("trace-id").textContent = response.headers.get("X-Request-ID") ?? "–";
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new ApiError(
      problem?.error?.message ?? `The server answered ${response.status}.`,
      response.status,
      problem?.error?.code,
    );
  }
  return response;
}

export async function sha256(blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function readableSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KiB", "MiB", "GiB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}
