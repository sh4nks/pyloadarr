document.body.addEventListener("change", (event) => {
  const selectAll = event.target.closest("[data-select-all]");
  if (selectAll) {
    selectAll.form.querySelectorAll("input[name='selected']").forEach((checkbox) => {
      checkbox.checked = selectAll.checked;
    });
    return;
  }

  const selectLinks = event.target.closest("[data-select-links]");
  if (selectLinks) {
    const links = selectLinks.closest(".package-details").querySelectorAll("input[name='selected_links']");
    links.forEach((checkbox) => {
      checkbox.checked = selectLinks.checked;
    });
  }
});

const LINK_CHECKBOX = "input[name='selected_links']";
let lastClickedLinkId = null;

function selectableLinkAt(target) {
  const link = target.closest?.(".link");
  return link?.querySelector(LINK_CHECKBOX) ? link : null;
}

document.body.addEventListener("mousedown", (event) => {
  // Shift+click would otherwise mark the text between the two links
  if (event.shiftKey && selectableLinkAt(event.target)) {
    event.preventDefault();
  }
});

document.body.addEventListener("click", (event) => {
  const link = selectableLinkAt(event.target);
  if (!link) {
    return;
  }

  const checkbox = link.querySelector(LINK_CHECKBOX);
  if (event.target !== checkbox) {
    const isMarkingText = !document.getSelection().isCollapsed;
    if (isMarkingText || event.target.closest("button, a, [data-drag-handle]")) {
      return;
    }
    checkbox.checked = !checkbox.checked;
  }

  const links = [...link.parentElement.children];
  const lastClicked = links.find((item) => item.id === lastClickedLinkId);
  if (event.shiftKey && lastClicked) {
    const [first, last] = [links.indexOf(lastClicked), links.indexOf(link)].sort((a, b) => a - b);
    links.slice(first, last + 1).forEach((item) => {
      item.querySelector(LINK_CHECKBOX).checked = checkbox.checked;
    });
  }
  lastClickedLinkId = link.id;
});

const drag = { item: null, list: null, nextSibling: null, orders: [] };

function siblingItemAt(target) {
  let item = target.closest("[data-sortable-item]");
  while (item && item.parentElement !== drag.list) {
    item = item.parentElement.closest("[data-sortable-item]");
  }
  return item;
}

function finishDrag() {
  drag.item.classList.remove("dragging");
  document.body.classList.remove("is-dragging");
  drag.item = null;
}

document.body.addEventListener("dragstart", (event) => {
  const handle = event.target.closest?.("[data-drag-handle]");
  if (!handle) {
    return;
  }

  drag.item = handle.closest("[data-sortable-item]");
  drag.list = drag.item.parentElement;
  drag.nextSibling = drag.item.nextElementSibling;
  drag.orders = [...drag.list.children].map((item) => item.dataset.order);

  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", drag.item.id);
  event.dataTransfer.setDragImage(drag.item, 0, 0);
  event.stopPropagation();

  drag.item.classList.add("dragging");
  document.body.classList.add("is-dragging");
});

document.body.addEventListener("dragover", (event) => {
  if (!drag.item) {
    return;
  }
  event.preventDefault();

  const over = siblingItemAt(event.target);
  if (!over || over === drag.item) {
    return;
  }

  const { top, height } = over.getBoundingClientRect();
  const isBelowMiddle = event.clientY > top + height / 2;
  drag.list.insertBefore(drag.item, isBelowMiddle ? over.nextElementSibling : over);
});

document.body.addEventListener("drop", (event) => {
  if (drag.item) {
    event.preventDefault();
  }
});

document.body.addEventListener("dragend", (event) => {
  if (!drag.item) {
    return;
  }

  const { item, list, nextSibling, orders } = drag;
  finishDrag();

  if (event.dataTransfer.dropEffect === "none") {
    list.insertBefore(item, nextSibling);
    return;
  }

  const position = orders[[...list.children].indexOf(item)];
  if (position !== item.dataset.order) {
    htmx.ajax("POST", item.dataset.orderUrl, { source: item, values: { position } });
  }
});

SHORTCUTS["/"] = () => document.getElementById("package-search").focus();

SHORTCUTS.Delete = () => {
  if (document.querySelector("input[name='selected']:checked")) {
    document.getElementById("bulk-delete")?.click();
    return;
  }
  document
    .querySelector(`${LINK_CHECKBOX}:checked`)
    ?.closest(".package")
    .querySelector("[id^='links-delete-']")
    ?.click();
};
