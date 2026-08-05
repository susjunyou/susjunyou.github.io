// Colour-theme toggle. The <head> applies the stored choice before first paint;
// this only handles the click. Everything else on the page is plain HTML + CSS.
(function () {
  var root = document.documentElement;
  var btn = document.querySelector("[data-theme-toggle]");
  if (!btn) return;
  function current() {
    return root.dataset.theme ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  }
  function sync() { btn.setAttribute("aria-pressed", String(current() === "dark")); }
  btn.addEventListener("click", function () {
    root.dataset.theme = current() === "dark" ? "light" : "dark";
    try { localStorage.setItem("theme", root.dataset.theme); } catch (e) {}
    sync();
  });
  sync();
})();
