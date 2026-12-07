const ACTIONS = {
  activate: "pyloadActivateInteractive",
  activated: "pyloadActivatedInteractive",
  size: "pyloadIframeSize",
  submitResponse: "pyloadSubmitResponse",
};

function isCaptchaWaiting() {
  return document.querySelector("[data-captcha-waiting]");
}

const pageTitle = document.title;

function markTabTitle(isWaiting) {
  document.title = isWaiting ? `(!) ${pageTitle}` : pageTitle;
}

const NOTIFY_SETTING = "pyload.notifyAboutCaptchas";

const canNotify = "Notification" in window && window.isSecureContext;

function wantsNotifications() {
  return canNotify && Notification.permission === "granted" && localStorage.getItem(NOTIFY_SETTING) === "on";
}

function keepWatchingInBackground() {
  document.documentElement.toggleAttribute("data-watch-in-background", wantsNotifications());
}

function showNotifyChoice() {
  const choice = document.querySelector("[data-notify-about-captchas]");
  if (choice) {
    choice.checked = wantsNotifications();
    choice.closest("[data-notify-choice]").hidden = !canNotify;
  }
}

document.body.addEventListener("change", async (event) => {
  const choice = event.target.closest("[data-notify-about-captchas]");
  if (!choice) {
    return;
  }

  const isAllowed = choice.checked && (await Notification.requestPermission()) === "granted";
  if (choice.checked && !isAllowed) {
    document.body.dispatchEvent(
      new CustomEvent("showToast", { detail: { message: choice.dataset.blockedMessage, level: "error" } }),
    );
  }
  localStorage.setItem(NOTIFY_SETTING, isAllowed ? "on" : "off");
  keepWatchingInBackground();
  showNotifyChoice();
});

let notification = null;

function notifyOnDesktop(indicator) {
  if (!wantsNotifications() || document.visibilityState === "visible") {
    return;
  }

  try {
    notification = new Notification(pageTitle, { body: indicator.dataset.captchaWaiting, tag: "pyload-captcha" });
  } catch {
    return;
  }
  notification.addEventListener("click", () => {
    window.focus();
    indicator.click();
  });
}

function withdrawNotification() {
  notification?.close();
  notification = null;
}

let wasCaptchaWaiting = Boolean(isCaptchaWaiting());
markTabTitle(wasCaptchaWaiting);
keepWatchingInBackground();

document.body.addEventListener("htmx:afterSettle", () => {
  showNotifyChoice();

  const indicator = isCaptchaWaiting();
  if (indicator && !wasCaptchaWaiting) {
    document.body.dispatchEvent(
      new CustomEvent("showToast", { detail: { message: indicator.dataset.captchaWaiting } }),
    );
    notifyOnDesktop(indicator);
  }
  if (!indicator) {
    withdrawNotification();
  }
  wasCaptchaWaiting = Boolean(indicator);
  markTabTitle(wasCaptchaWaiting);
});

function submitResult(form, result) {
  form.elements.result.value = result;
  form.requestSubmit();
}

document.body.addEventListener("click", (event) => {
  const image = event.target.closest("[data-captcha-position]");
  if (!image) {
    return;
  }

  const { left, top, width, height } = image.getBoundingClientRect();
  const x = Math.round(((event.clientX - left) * image.naturalWidth) / width);
  const y = Math.round(((event.clientY - top) * image.naturalHeight) / height);
  submitResult(image.form ?? image.closest("form"), `${x},${y}`);
});

function captchaFrame() {
  return document.querySelector("[data-captcha-frame]");
}

function parseMessage(data) {
  if (typeof data !== "string") {
    return null;
  }
  try {
    return JSON.parse(data);
  } catch {
    return null;
  }
}

function showFrame(frame) {
  const browserCaptcha = frame.closest(".captcha-browser");
  browserCaptcha.querySelector(".captcha-frame-scroll").hidden = false;
  browserCaptcha.querySelector(".captcha-note").hidden = true;
}

function clipFrameTo(frame, rect) {
  const clip = frame.closest(".captcha-frame-clip");
  clip.style.width = `${rect.right - rect.left}px`;
  clip.style.height = `${rect.bottom - rect.top}px`;
  frame.style.left = `${-rect.left}px`;
  frame.style.top = `${-rect.top}px`;
  frame.style.width = `${Math.max(rect.right, frame.offsetWidth)}px`;
  frame.style.height = `${Math.max(rect.bottom, frame.offsetHeight)}px`;
}

document.addEventListener(
  "load",
  (event) => {
    const frame = event.target;
    if (!(frame instanceof HTMLIFrameElement) || !frame.matches("[data-captcha-frame]")) {
      return;
    }

    const params = JSON.parse(frame.closest("[data-captcha-params]").dataset.captchaParams);
    frame.contentWindow.postMessage(JSON.stringify({ actionCode: ACTIONS.activate, params }), "*");
  },
  true,
);

window.addEventListener("message", (event) => {
  const frame = captchaFrame();
  if (!frame || event.source !== frame.contentWindow) {
    return;
  }

  const message = parseMessage(event.data);
  if (message?.actionCode === ACTIONS.activated) {
    showFrame(frame);
  } else if (message?.actionCode === ACTIONS.size) {
    clipFrameTo(frame, message.params.rect);
  } else if (message?.actionCode === ACTIONS.submitResponse) {
    const { response } = message.params;
    if (typeof response === "string") {
      submitResult(frame.closest("form"), response);
    } else if (response?.constructor === Object) {
      submitResult(frame.closest("form"), JSON.stringify(response));
    }
  }
});
