/* After the waiting-list form is sent: the address it went to, and what to do
   when no email comes. The address is remembered by the browser alone, in this
   tab: it is never in the page's own address. */
import { useEffect, useState } from "react";
import { locale, T, t } from "../i18n";

const KEY = "waiting-list";
/** As the server has it (travel/views_newsletter.py): five minutes apart, three in a day. */
export const WAIT = 5 * 60_000;
export const MOST = 3;

interface Sent { email: string; at: number; times: number }

function last(): Sent | null {
  try { return JSON.parse(sessionStorage.getItem(KEY) ?? "null") as Sent | null; } catch { return null; }
}

/** Remember the address as its form goes off. */
export function remember(email: string) {
  const before = last(), to = email.trim();
  const again = before?.email === to ? before : null;
  // Sent sooner than the server sends another: the first email's time still counts.
  const now = !again || Date.now() - again.at >= WAIT;
  try {
    sessionStorage.setItem(KEY, JSON.stringify(now ? { email: to, at: Date.now(), times: (again?.times ?? 0) + 1 } : again));
  } catch { /* the page then says "your address" */ }
}

/** Only "Check your inbox" on the page while it is what one came back to (index.html, site.css). */
export function useSent() {
  useEffect(() => {
    const look = () => {
      const root = document.documentElement;
      const was = root.classList.contains("sent"), is = location.hash === "#joined";
      root.classList.toggle("sent", is);
      // The rest of the page is back: go where the link led.
      if (was && !is) document.getElementById(location.hash.slice(1))?.scrollIntoView({ behavior: "instant" });
    };
    look();
    addEventListener("hashchange", look);
    return () => removeEventListener("hashchange", look);
  }, []);
}

export function Joined({ app, lang }: { app: string; lang: string }) {
  const [sent, setSent] = useState<Sent | null>(null);
  const [early, setEarly] = useState(true);
  const [going, setGoing] = useState(false);
  useEffect(() => {
    const look = () => { setSent(last()); setGoing(false); };
    look();
    addEventListener("hashchange", look);
    addEventListener("pageshow", look);
    return () => { removeEventListener("hashchange", look); removeEventListener("pageshow", look); };
  }, []);
  const from = sent ? sent.at + WAIT : 0;
  useEffect(() => {
    const left = from - Date.now();
    setEarly(left > 0);
    if (left <= 0) return;
    const timer = setTimeout(() => setEarly(false), left);
    return () => clearTimeout(timer);
  }, [from]);
  const another = () => {
    try { sessionStorage.removeItem(KEY); } catch { /* nothing kept */ }
    setTimeout(() => document.getElementById("email")?.focus({ preventScroll: true }), 50);
  };
  return (
    <div className="done" id="joined" role="status">
      <p><span className="tag">{t("One more step")}</span></p>
      <h2>{t("Check your inbox")}</h2>
      <p>{sent
        ? <T text="We've sent an email with a link to <b>{email}</b>. Open it to confirm your address, and you're on the list." email={sent.email} b={<b />} />
        : t("We've sent you an email with a link. Open it to confirm your address, and you're on the list.")}</p>
      <p className="small muted">{t("It can take a minute or two. If it doesn't come, look in your spam folder.")} {t("If you had already confirmed this address, you're on the list and no email comes.")}</p>
      {sent && sent.times < MOST && (
        <form method="post" action={`${app}/newsletter/`} onSubmit={() => { remember(sent.email); setGoing(true); }}>
          <input type="hidden" name="language" value={lang} />
          <input type="hidden" name="email" value={sent.email} />
          <button className="button" disabled={early || going}>{t("Send it again")}</button>
          {early && <p className="small muted">{t("You can ask for it again at {time}.", { time: new Date(from).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" }) })}</p>}
        </form>
      )}
      {sent && sent.times >= MOST && (
        <p className="small"><T text="We've sent it {count} times today. If it isn't in your spam folder either, <a>write to us</a>." count={MOST} a={<a href={`${app}/contact/`} />} /></p>
      )}
      <p><a href="#join" onClick={another}>{t("Use another address")}</a></p>
    </div>
  );
}
