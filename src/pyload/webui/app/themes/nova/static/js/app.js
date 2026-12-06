const TOAST_LIFETIME_MS = 5000;

const toasts = document.getElementById("toasts");

function dismissLater(toast) {
  setTimeout(() => toast.remove(), TOAST_LIFETIME_MS);
}

function isShowing(message) {
  return [...toasts.children].some((toast) => toast.textContent === message);
}

function showToast(message, level = "info") {
  if (isShowing(message)) {
    return;
  }

  const toast = document.createElement("div");
  toast.className = `toast toast-${level}`;
  toast.textContent = message;
  toasts.append(toast);
  dismissLater(toast);
}

toasts.querySelectorAll(".toast").forEach(dismissLater);

document.body.addEventListener("showToast", (event) => {
  showToast(event.detail.message ?? event.detail.value, event.detail.level);
});

document.body.addEventListener("htmx:responseError", (event) => {
  const { status, statusText } = event.detail.xhr;
  showToast(`${status} ${statusText}`, "error");
});

document.body.addEventListener("htmx:sendError", () => {
  showToast(toasts.dataset.offlineMessage, "error");
});

function openDialog(id) {
  const dialog = document.getElementById(id);
  if (dialog.open) {
    dialog.querySelector("[autofocus]")?.focus();
  } else {
    dialog.showModal();
  }
}

document.body.addEventListener("click", (event) => {
  const opener = event.target.closest("[data-open-dialog]");
  if (opener) {
    openDialog(opener.dataset.openDialog);
    return;
  }

  const closer = event.target.closest("[data-close-dialog]");
  if (closer) {
    closer.closest("dialog").close();
  }
});

document.body.addEventListener("openDialog", (event) => {
  openDialog(event.detail.id);
});

document.body.addEventListener("closeDialog", (event) => {
  document.getElementById(event.detail.id).close();
});

document.addEventListener(
  "close",
  (event) => {
    if (event.target.matches?.("dialog[data-empty-on-close]")) {
      event.target.replaceChildren();
    }
  },
  true,
);
