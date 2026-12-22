/* Send uncaught browser errors to the server, which logs them (and so
   reports them to Sentry when that is on). Only the message, the script and
   line, and the page's path: never form values or the page's text. At most
   five a page load, so a loop can't flood the log. */
let sent = 0;
let token = "";

export function report(message: unknown, source = "", line = 0, column = 0, stack?: string) {
  if (sent >= 5 || !token) return;
  sent += 1;
  void fetch("/client-error/", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": token },
    body: JSON.stringify({
      message: String(message || "").slice(0, 500),
      source: String(source || "").slice(0, 300),
      line, column,
      stack: String(stack || "").slice(0, 2000),
      path: location.pathname,
    }),
    keepalive: true,
  }).catch(() => {});
}

export function watchErrors(csrf: string, signedIn: boolean) {
  token = signedIn ? csrf : "";
  addEventListener("error", (e) => {
    if (!e.message) return; // a failed image or script load, not a script error
    report(e.message, e.filename, e.lineno, e.colno, e.error?.stack);
  });
  addEventListener("unhandledrejection", (e) => {
    const r = e.reason || {};
    report("Unhandled promise rejection: " + (r.message || r), "", 0, 0, r.stack);
  });
}
