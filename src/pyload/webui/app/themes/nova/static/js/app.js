const TOAST_LIFETIME_MS = 5000;

const toasts = document.getElementById("toasts");

function dismissLater(toast) {
  setTimeout(() => toast.remove(), TOAST_LIFETIME_MS);
}

function showToast(message, level = "info") {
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
