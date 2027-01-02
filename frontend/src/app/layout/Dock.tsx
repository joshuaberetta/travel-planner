/* The assistant, docked at the bottom of every page on wider screens: a small
   window when open, a bar when minimised, nothing when closed. Vee's button in
   the menu opens it. It keeps its place as you move between pages, and offers
   the page you are on as context. On a phone that button leads to Vee's page. */
import { useEffect, useState, useSyncExternalStore } from "react";
import { Chat } from "../components/Chat";
import { Globe } from "../components/Globe";
import { Icon } from "../components/Icon";
import { useAssistant } from "../lib/assistant";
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

/* The menu's button and the window share how it stands. */
let mode: Mode = typeof localStorage === "undefined" ? "closed" : saved();
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
function setMode(next: Mode) { mode = next; keep(next); listeners.forEach((l) => l()); }

/** Opens the window. On Vee's own page, where it would be a second copy, the box to write in. */
export function openVee() {
  const box = document.getElementById("chat-text");
  if (box) box.focus(); else setMode("open");
}

const phone = () => (typeof matchMedia === "undefined" ? null : matchMedia("(max-width: 760px)"));
const onTurn = (l: () => void) => { const q = phone(); q?.addEventListener("change", l); return () => q?.removeEventListener("change", l); };

export function Dock() {
  const { page } = useRouter();
  const now = useSyncExternalStore(subscribe, () => mode);
  const small = useSyncExternalStore(onTurn, () => !!phone()?.matches);
  if (now === "closed" || small || page.component === "Assistant") return null;
  return <Window mode={now} />;
}

function Window({ mode }: { mode: Mode }) {
  const shared = useShared();
  const assistant = useAssistant(null);
  const { state } = assistant;

  const close = () => setMode("closed");
  const [telling, setTelling] = useState(false);
  useEffect(() => {
    if (mode !== "open") return;
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") setMode("small"); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [mode]);

  if (mode === "small") {
    return (
      <div className="dock small">
        <button type="button" className="dock-title" aria-expanded="false" onClick={() => setMode("open")}>
          <Globe thinking={state.working} size={20} /><span>Vee</span>
        </button>
        <button type="button" aria-label={t("Close")} onClick={close}><Icon name="close" /></button>
      </div>
    );
  }
  return (
    <section className="dock open" aria-label={t("Assistant")}>
      <header className="dock-head">
        <button type="button" className="dock-title" aria-expanded="true" title={t("Minimise")} onClick={() => setMode("small")}>
          <Globe thinking={state.working} size={20} /><span>Vee</span>
        </button>
        <button type="button" aria-expanded={telling} aria-label={t("How Vee uses your plans")} title={t("How Vee uses your plans")} onClick={() => setTelling((on) => !on)}><Icon name="info" /></button>
        <a href="/assistant/" aria-label={t("Open the full page")} title={t("Open the full page")}><Icon name="fit" /></a>
        <button type="button" aria-label={t("Minimise")} title={t("Minimise")} onClick={() => setMode("small")}><Icon name="minus" /></button>
        <button type="button" aria-label={t("Close")} title={t("Close")} onClick={close}><Icon name="close" /></button>
      </header>
      {assistant.loaded ? <Chat assistant={assistant} about={shared.about ?? null} compact telling={telling} told={() => setTelling(false)} /> : <p className="muted dock-wait under-way" role="status"><Globe thinking size={26} />{t("Loading…")}</p>}
    </section>
  );
}
