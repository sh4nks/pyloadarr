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
