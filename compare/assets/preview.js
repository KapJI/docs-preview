/* The page holds the marked article, and the article as built in a template.
   show() runs before the theme starts, so the theme sets up whichever is on. */
window.docsPreview = (() => {
  const KEY = "docs-preview-changes";
  let current = -1;
  const isOn = () => {
    try { return localStorage.getItem(KEY) !== "off"; } catch { return true; }
  };
  const stops = () => {
    const marks = document.querySelectorAll(
      `.docs-preview-marked :is(ins, del, .docs-preview-added, .docs-preview-removed,
        .docs-preview-link, .docs-preview-format)`);
    const blocks = [...marks].map((mark) =>
      mark.closest(".docs-preview-code, p, li, tr, h1, h2, h3, h4, h5, h6, dt, dd") || mark);
    return [...new Set(blocks)];
  };
  const reveal = (block) => {
    for (let box = block; box; box = box.parentElement) {
      if (box.matches("details")) box.open = true;
      if (box.matches(".tabbed-block")) {
        const tab = [...box.parentElement.children].indexOf(box);
        box.closest(".tabbed-set").querySelectorAll(":scope > input")[tab]?.click();
      }
    }
  };
  const controls = () => document.querySelector("[data-docs-preview-controls]");
  const update = () => {
    const box = controls();
    if (!box) return;
    const total = isOn() ? stops().length : 0;
    box.querySelector("input").checked = isOn();
    box.querySelector(".docs-preview-steps").hidden = !total;
    box.querySelector("[data-part=position]").textContent =
      current < 0 ? `${total}` : `${current + 1}/${total}`;
    for (const link of box.querySelectorAll("li a")) {
      if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
  };
  document.addEventListener("click", (event) => {
    const list = controls()?.querySelector("details");
    if (list?.open && !event.target.closest("[data-docs-preview-controls] summary")) list.open = false;
    const step = event.target.closest("[data-docs-preview-controls] [data-step]");
    if (!step) return;
    const blocks = stops();
    if (!blocks.length) return;
    const by = Number(step.dataset.step);
    current = current < 0 && by < 0 ? blocks.length - 1 : (current + by + blocks.length) % blocks.length;
    document.querySelector(".docs-preview-current")?.classList.remove("docs-preview-current");
    blocks[current].classList.add("docs-preview-current");
    reveal(blocks[current]);
    blocks[current].scrollIntoView({ block: "center", behavior: "smooth" });
    update();
  });
  document.addEventListener("change", (event) => {
    if (!event.target.matches("[data-docs-preview-controls] input")) return;
    try { localStorage.setItem(KEY, event.target.checked ? "on" : "off"); } catch { event.target.checked = isOn(); return; }
    location.reload();
  });
  document.addEventListener("DOMContentLoaded", () => {
    // The theme replaces the content without loading the page.
    if (window.document$) window.document$.subscribe(() => { current = -1; update(); });
    else update();
  });
  return {
    show() {
      const original = document.querySelector("template[data-docs-preview]");
      if (original && !isOn()) {
        original.previousElementSibling.replaceWith(original.content.cloneNode(true));
      }
    },
  };
})();
