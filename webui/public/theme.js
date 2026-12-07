// Vor dem ersten Rendern: Dunkelmodus aus Einstellung oder System (CSP-konform als eigene Datei)
(function () {
  try {
    var t = localStorage.getItem("studi-theme");
    var dark = t ? t === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    if (dark) document.documentElement.classList.add("dark");
  } catch (e) {}
})();
