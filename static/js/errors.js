/* Send uncaught browser errors to the server, which logs them (and so
   reports them to Sentry when that is on). Only the message, the script and
   line, and the page's path: never form values or the page's text. At most
   five a page, so a loop can't flood the log. */
(function () {
  "use strict";
  let sent = 0;
  const token = document.querySelector('meta[name="csrf-token"]');
  function report(message, source, line, column, stack) {
    if (sent >= 5 || !token) return;
    sent += 1;
    const body = JSON.stringify({
      message: String(message || "").slice(0, 500),
      source: String(source || "").slice(0, 300),
      line: line || 0,
      column: column || 0,
      stack: String(stack || "").slice(0, 2000),
      path: location.pathname,
    });
    fetch("/client-error/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": token.content },
      body,
      keepalive: true,
    }).catch(() => {});
  }
  window.addEventListener("error", (e) => {
    if (!e.message) return; // a failed image or script load, not a script error
    report(e.message, e.filename, e.lineno, e.colno, e.error && e.error.stack);
  });
  window.addEventListener("unhandledrejection", (e) => {
    const r = e.reason || {};
    report("Unhandled promise rejection: " + (r.message || r), "", 0, 0, r.stack);
  });
})();
