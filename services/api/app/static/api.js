// Talking to the API: one place that sends requests and understands its errors.

import { $ } from "./ui.js";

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

export async function sendJson(method, path, value) {
  const headers = { "Content-Type": "application/json" };
  return (await request(method, path, { body: JSON.stringify(value), headers })).json();
}
