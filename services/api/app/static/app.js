const $ = (id) => document.getElementById(id);

function showMessage(text, state) {
  $("message").textContent = text;
  $("message").dataset.state = state;
}

async function sha256(blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

// Every call to the API goes through here, so the page can show its request id.
async function request(method, path, body) {
  const response = await fetch(path, { method, body });
  $("trace-request").textContent = `${method} ${path}`;
  $("trace-status").textContent = response.status;
  $("trace-id").textContent = response.headers.get("X-Request-ID") ?? "–";
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(problem?.error?.message ?? `The server answered ${response.status}.`);
  }
  return response;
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
  for (const content of [file.original_name, `${file.size_bytes} B`, hash, added]) {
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

async function uploadFile(event) {
  event.preventDefault();
  const file = $("file-input").files[0];
  $("upload-button").disabled = true;
  showMessage(`Uploading ${file.name}…`, "");
  try {
    const form = new FormData();
    form.append("file", file);
    const localHash = await sha256(file);
    const stored = await (await request("POST", "/api/files", form)).json();
    if (stored.sha256 !== localHash) throw new Error("The server received different bytes.");
    showMessage(`Uploaded ${stored.original_name}: ${stored.size_bytes} bytes, SHA-256 matches.`, "good");
    $("upload-form").reset();
    await refreshFiles();
  } catch (error) {
    showMessage(`Upload failed. ${error.message}`, "bad");
  } finally {
    $("upload-button").disabled = false;
    await refreshHealth();
  }
}

async function verifyFile(file) {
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

$("upload-form").addEventListener("submit", uploadFile);
refreshHealth();
refreshFiles();
