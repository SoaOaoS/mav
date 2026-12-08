/* Before the first paint: the theme you chose (no flash), else the system's. */
(function () {
  try {
    var t = localStorage.getItem("mav-docs-theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (_) {}
})();
