/* The page behind a one-time upload link. The key is the part of the address
   after "#", which a browser never sends: it goes to the server in the body of
   a request only, and is taken out of the address bar at once. */
(function () {
  "use strict";
  var texts = document.getElementById("texts").dataset;
  var key = location.hash.slice(1);
  var form = document.getElementById("form");
  var result = document.getElementById("result");
  var wait = document.getElementById("wait");
  var send = document.getElementById("send");
  try { history.replaceState(null, "", location.pathname); } catch (e) { /* stays as it is */ }

  var say = function (text, bad) {
    result.textContent = text;
    result.className = bad ? "msg bad" : "msg";
    result.hidden = false;
  };
  var post = function (to, body) {
    return fetch(to, { method: "POST", body: body, credentials: "omit", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, status: r.status, data: data }; }); });
  };
  var closed = function (text) { wait.hidden = true; form.hidden = true; say(text || texts.gone, true); };

  if (!key) { closed(); return; }
  var first = new FormData();
  first.append("token", key);
  post(texts.about, first).then(function (r) {
    if (!r.ok) { closed(r.data.error); return; }
    document.getElementById("name").textContent = r.data.name;
    document.getElementById("facts").textContent = [r.data.amount, r.data.date].filter(Boolean).join(" · ");
    wait.hidden = true;
    form.hidden = false;
  }).catch(function () { closed(texts.failed); });

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var body = new FormData(form);
    body.append("token", key);
    send.disabled = true;
    say(texts.sending, false);
    post(texts.to, body).then(function (r) {
      if (r.ok) { form.hidden = true; say(texts.done, false); return; }
      // Used up, run out or refused too often: nothing more to do here.
      if (r.status === 404 || r.status === 429) { closed(r.data.error); return; }
      send.disabled = false;
      say(r.data.error || texts.failed, true);
    }).catch(function () { send.disabled = false; say(texts.failed, true); });
  });
})();
