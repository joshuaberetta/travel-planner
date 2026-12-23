/* The assistant, docked at the bottom of every page: a button when closed,
   a small window when open, a bar when minimised. It keeps its place as you
   move between pages, and offers the page you are on as context. */
import { useEffect, useState } from "react";
import { Chat } from "../components/Chat";
import { Icon } from "../components/Icon";
import { useAssistant } from "../lib/assistant";
import { useRouter, useShared } from "../lib/router";
import { t } from "../../i18n";

type Mode = "closed" | "open" | "small";
const KEY = "assistant-dock";

function saved(): { mode: Mode; chat: number | null } {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || "{}");
    return { mode: raw.mode === "open" || raw.mode === "small" ? raw.mode : "closed", chat: typeof raw.chat === "number" ? raw.chat : null };
  } catch { return { mode: "closed", chat: null }; }
}

export function Dock() {
  const { page } = useRouter();
  const [mode, setMode] = useState<Mode>(() => saved().mode);
  // On the assistant's own page the dock would be a second copy of it.
  if (page.component === "Assistant") return null;
  if (mode === "closed") {
    return (
      <button type="button" className="dock-button" onClick={() => setMode("open")}>
        <Icon name="chat" /><span>{t("Ask the assistant")}</span>
      </button>
    );
  }
  return <Window mode={mode} setMode={setMode} />;
}

function Window({ mode, setMode }: { mode: Mode; setMode: (m: Mode) => void }) {
  const shared = useShared();
  const assistant = useAssistant(null, saved().chat);
  const { state } = assistant;

  useEffect(() => {
    try { localStorage.setItem(KEY, JSON.stringify({ mode, chat: state.chat })); } catch { /* private mode */ }
  }, [mode, state.chat]);
  const close = () => { try { localStorage.setItem(KEY, JSON.stringify({ mode: "closed", chat: state.chat })); } catch { /* private mode */ } setMode("closed"); };
  useEffect(() => {
    if (mode !== "open") return;
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") setMode("small"); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [mode, setMode]);

  const title = state.title || t("New conversation");
  if (mode === "small") {
    return (
      <div className="dock small">
        <button type="button" className="dock-title" aria-expanded="false" onClick={() => setMode("open")}>
          {state.working ? <span className="chat-dot" /> : <Icon name="chat" />}<span>{title}</span>
        </button>
        <button type="button" aria-label={t("Close")} onClick={close}><Icon name="close" /></button>
      </div>
    );
  }
  return (
    <section className="dock open" aria-label={t("Assistant")}>
      <header className="dock-head">
        <button type="button" className="dock-title" aria-expanded="true" title={t("Minimise")} onClick={() => setMode("small")}>
          {state.working ? <span className="chat-dot" /> : <Icon name="chat" />}<span>{title}</span>
        </button>
        {state.chats.length > 0 && (
          <label className="dock-chats" title={t("Conversations")}>
            <Icon name="list" />
            <select aria-label={t("Conversations")} value={state.chat ?? ""} onChange={(e) => assistant.open(e.target.value ? Number(e.target.value) : null)}>
              <option value="">{t("New conversation")}</option>
              {state.chats.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
            </select>
          </label>
        )}
        <button type="button" aria-label={t("New conversation")} title={t("New conversation")} disabled={state.chat === null} onClick={() => assistant.open(null)}><Icon name="plus" /></button>
        <a href={state.chat ? `/assistant/${state.chat}/` : "/assistant/"} aria-label={t("Open the full page")} title={t("Open the full page")}><Icon name="fit" /></a>
        <button type="button" aria-label={t("Minimise")} title={t("Minimise")} onClick={() => setMode("small")}><Icon name="minus" /></button>
        <button type="button" aria-label={t("Close")} title={t("Close")} onClick={close}><Icon name="close" /></button>
      </header>
      {assistant.loaded ? <Chat assistant={assistant} about={shared.about ?? null} compact /> : <p className="muted dock-wait">{t("Loading…")}</p>}
    </section>
  );
}
