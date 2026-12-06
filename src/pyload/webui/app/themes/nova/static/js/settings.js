document.body.addEventListener("click", (event) => {
  const menuItem = event.target.closest("[data-menu-item]");
  if (!menuItem) {
    return;
  }

  menuItem.closest("[data-menu]").querySelector("[aria-current]")?.removeAttribute("aria-current");
  menuItem.setAttribute("aria-current", "true");
});

document.body.addEventListener("input", (event) => {
  const filter = event.target.closest("[data-menu-filter]");
  if (!filter) {
    return;
  }

  const menu = document.querySelector(filter.dataset.menuFilter);
  const query = filter.value.trim().toLowerCase();
  let visibleCount = 0;
  menu.querySelectorAll("[data-menu-item]").forEach((item) => {
    item.hidden = !item.dataset.menuItem.toLowerCase().includes(query);
    visibleCount += item.hidden ? 0 : 1;
  });
  menu.querySelector("[data-menu-empty]").hidden = visibleCount > 0;
});

const pathChooser = document.getElementById("path-chooser");
let browsedInput = null;

document.body.addEventListener("click", (event) => {
  const browseButton = event.target.closest("[data-browse-input]");
  if (browseButton) {
    browsedInput = document.getElementById(browseButton.dataset.browseInput);
    const query = new URLSearchParams({ kind: browseButton.dataset.browseFor, path: browsedInput.value });
    htmx.ajax("GET", `${pathChooser.dataset.browseUrl}?${query}`, { target: pathChooser, swap: "innerHTML" });
    return;
  }

  const chosen = event.target.closest("[data-choose-path]");
  if (chosen && browsedInput) {
    browsedInput.value = chosen.dataset.choosePath;
    pathChooser.close();
  }
});

const copySelectedValue = async (input) => {
  input.select();
  try {
    await navigator.clipboard.writeText(input.value);
    return true;
  } catch {
    return document.execCommand("copy");
  }
};

document.body.addEventListener("click", async (event) => {
  const copyButton = event.target.closest("[data-copy-from]");
  if (!copyButton) {
    return;
  }

  if (await copySelectedValue(document.getElementById(copyButton.dataset.copyFrom))) {
    document.body.dispatchEvent(
      new CustomEvent("showToast", { detail: { message: copyButton.dataset.copiedMessage } }),
    );
  }
});

function twoDigits(number) {
  return String(number).padStart(2, "0");
}

function formatInBrowserTimeZone(date) {
  const day = [date.getFullYear(), twoDigits(date.getMonth() + 1), twoDigits(date.getDate())].join("-");
  return `${day} ${twoDigits(date.getHours())}:${twoDigits(date.getMinutes())}`;
}

document.body.addEventListener("htmx:afterSettle", () => {
  document.querySelectorAll("time[data-local-time]").forEach((time) => {
    time.textContent = formatInBrowserTimeZone(new Date(time.dateTime));
  });
});

document.body.addEventListener("htmx:configRequest", (event) => {
  event.detail.elt.querySelectorAll?.("input[data-epoch-milliseconds][name]").forEach((input) => {
    if (input.value) {
      event.detail.parameters[input.name] = String(new Date(input.value).getTime());
    }
  });
});
