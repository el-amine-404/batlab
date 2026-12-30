// The theme, before the page is drawn (no flash of the other one): photos:theme is system, light or dark; System
// follows the device. Kept in this small file, not inline: the page's policy runs no inline script.
(function () {
  var t = "system";
  try { t = localStorage.getItem("photos:theme") || "system"; } catch (e) { /* storage off: the device's */ }
  var dark = t === "dark" || (t !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
