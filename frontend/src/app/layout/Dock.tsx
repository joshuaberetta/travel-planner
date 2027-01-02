/* The assistant, docked at the bottom of every page: a button when closed,
   a small window when open, a bar when minimised. It keeps its place as you
   move between pages, and offers the page you are on as context. */
import { useEffect, useRef, useState } from "react";
import { Chat } from "../components/Chat";
import { Icon } from "../components/Icon";
import { LogoMark } from "../components/LogoMark";
import { useAssistant, useUnread } from "../lib/assistant";
import { useRouter, useShared } from "../lib/router";
import { t } from "../../i18n";

type Mode = "closed" | "open" | "small";
const KEY = "assistant-dock";

function saved(): Mode {
  try {
    const { mode } = JSON.parse(localStorage.getItem(KEY) || "{}");
    return mode === "open" || mode === "small" ? mode : "closed";
  } catch { return "closed"; }
}
function keep(mode: Mode) {
  try { localStorage.setItem(KEY, JSON.stringify({ mode })); } catch { /* private mode */ }
}

export function Dock() {
  const { page } = useRouter();
  const unread = useUnread();
  const [mode, setMode] = useState<Mode>(saved);
  // On the assistant's own page the dock would be a second copy of it.
  if (page.component === "Assistant") return null;
  if (mode === "closed") return <Opener unread={unread} open={() => setMode("open")} />;
  return <Window mode={mode} setMode={setMode} />;
}

/** What can be pressed or filled in, and so must not lie under the button. */
const CONTROLS = ["a", "button", "input", "select", "textarea", "summary", "label"].map((tag) => `#main ${tag}`).join();

/** The button that opens the assistant. It steps aside while something to press
    or fill in lies under it, and is back once that has moved on. */
function Opener({ unread, open }: { unread: boolean; open: () => void }) {
  const { page } = useRouter();
  const button = useRef<HTMLButtonElement>(null);
  const [aside, setAside] = useState(false);
  useEffect(() => {
    let timer = 0;
    const look = () => {
      const own = button.current;
      if (!own) return;
      const mine = own.getBoundingClientRect();
      setAside([...document.querySelectorAll(CONTROLS)].some((el) => {
        const box = el.getBoundingClientRect();
        return box.width > 0 && box.left < mine.right && box.right > mine.left && box.top < mine.bottom && box.bottom > mine.top;
      }));
    };
    const soon = () => { clearTimeout(timer); timer = window.setTimeout(look, 120); };
    soon();
    // The page also moves when something on it opens or arrives.
    const size = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(soon);
    size?.observe(document.body);
    window.addEventListener("scroll", soon, { passive: true });
    window.addEventListener("resize", soon);
    return () => {
      clearTimeout(timer);
      size?.disconnect();
      window.removeEventListener("scroll", soon);
      window.removeEventListener("resize", soon);
    };
  }, [page]);
  return (
      <button type="button" ref={button} className={aside ? "dock-button aside" : "dock-button"} onClick={open}>
        <Icon name="chat" /><span>{t("Ask Vee")}</span>
        {unread && <i className="notice"><i className="sr">{t("something new")}</i></i>}
      </button>
  );
}

function Window({ mode, setMode }: { mode: Mode; setMode: (m: Mode) => void }) {
  const shared = useShared();
  const assistant = useAssistant(null);
  const { state } = assistant;

  useEffect(() => { keep(mode); }, [mode]);
  const close = () => { keep("closed"); setMode("closed"); };
  useEffect(() => {
    if (mode !== "open") return;
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") setMode("small"); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [mode, setMode]);

  if (mode === "small") {
    return (
      <div className="dock small">
        <button type="button" className="dock-title" aria-expanded="false" onClick={() => setMode("open")}>
          {state.working ? <LogoMark working size={18} /> : <Icon name="chat" />}<span>Vee</span>
        </button>
        <button type="button" aria-label={t("Close")} onClick={close}><Icon name="close" /></button>
      </div>
    );
  }
  return (
    <section className="dock open" aria-label={t("Assistant")}>
      <header className="dock-head">
        <button type="button" className="dock-title" aria-expanded="true" title={t("Minimise")} onClick={() => setMode("small")}>
          <Icon name="chat" /><span>Vee</span>
        </button>
        <a href="/assistant/" aria-label={t("Open the full page")} title={t("Open the full page")}><Icon name="fit" /></a>
        <button type="button" aria-label={t("Minimise")} title={t("Minimise")} onClick={() => setMode("small")}><Icon name="minus" /></button>
        <button type="button" aria-label={t("Close")} title={t("Close")} onClick={close}><Icon name="close" /></button>
      </header>
      {assistant.loaded ? <Chat assistant={assistant} about={shared.about ?? null} compact /> : <p className="muted dock-wait under-way" role="status"><LogoMark working size={22} />{t("Loading…")}</p>}
    </section>
  );
}
