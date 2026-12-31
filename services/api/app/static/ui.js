// Small helpers every part of the page uses.

export const $ = (id) => document.getElementById(id);

export function showMessage(text, state = "") {
  $("message").textContent = text;
  $("message").dataset.state = state;
}

export function button(text, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  element.addEventListener("click", onClick);
  return element;
}

// Asks before something that cannot be undone. Closing the dialog in any other way means no.
export function askYes(title, text, action) {
  $("ask-title").textContent = title;
  $("ask-text").textContent = text;
  $("ask-yes").textContent = action;
  $("ask-dialog").returnValue = "";
  $("ask-dialog").showModal();
  return new Promise((resolve) => {
    $("ask-dialog").onclose = () => resolve($("ask-dialog").returnValue === "yes");
  });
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
