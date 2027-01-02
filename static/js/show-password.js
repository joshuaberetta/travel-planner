/* "Show" beside a password, on the pages without the app. Without this script
   the button isn't there. */
(function () {
  "use strict";
  document.querySelectorAll("[data-shows]").forEach(function (button) {
    var box = document.getElementById(button.dataset.shows), show = button.textContent;
    if (!box) return;
    button.hidden = false;
    button.addEventListener("click", function () {
      var shown = box.type === "password";
      box.type = shown ? "text" : "password";
      button.textContent = shown ? button.dataset.hide : show;
      button.setAttribute("aria-pressed", String(shown));
    });
    // Sent as a password, so that the browser offers to keep it and remembers no text.
    box.form.addEventListener("submit", function () { box.type = "password"; });
  });
})();
