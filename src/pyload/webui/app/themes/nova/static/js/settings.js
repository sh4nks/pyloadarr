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
  menu.querySelectorAll("[data-menu-group]").forEach((group) => {
    const hasMatch = group.querySelector("[data-menu-item]:not([hidden])") !== null;
    group.hidden = !hasMatch;
    if (query) {
      group.dataset.openBeforeSearch ??= group.open;
      group.open = hasMatch;
    } else if (group.dataset.openBeforeSearch) {
      group.open = group.dataset.openBeforeSearch === "true";
      delete group.dataset.openBeforeSearch;
    }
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

document.body.addEventListener("htmx:configRequest", (event) => {
  event.detail.elt.querySelectorAll?.("input[data-epoch-milliseconds][name]").forEach((input) => {
    if (input.value) {
      event.detail.parameters[input.name] = String(new Date(input.value).getTime());
    }
  });
});
