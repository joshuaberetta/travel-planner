/* The assistant: chat about your own plans. Questions are answered in the
   background on the server, so this page posts and then polls. */
import { useEffect, useRef, useState } from "react";
import { PageHead } from "@/components/bits";
import { notify, useShared } from "@/lib/router";
import { t } from "../../i18n";

interface Made { id: number; action: string; kind: string; label: string; undone: boolean }
interface Turn { id: number; asked: string; reply: string; status: "working" | "done" | "failed"; error: string; looked: number; changes: Made[] }
interface State { turns: Turn[]; working: boolean; blocked: string; full: boolean; usage: number }
interface Props extends State { urls: { send: string; state: string; new: string; undo: string; pricing: string } }

const LINK = /(https?:\/\/[^\s<>"')\]]+)/g;

/** Plain text with links made clickable; nothing else is interpreted. */
function Text({ text }: { text: string }) {
  return (
    <>
      {text.split(/\n{2,}/).map((para, i) => (
        <p key={i}>
          {para.split(LINK).map((part, j) => (j % 2 ? <a key={j} href={part}>{part.replace(/^https?:\/\/[^/]+/, "") || part}</a> : part))}
        </p>
      ))}
    </>
  );
}

function verb(action: string) {
  if (action === "create") return t("Added");
  if (action === "delete") return t("Deleted");
  return t("Changed");
}

export default function Assistant({ urls, ...first }: Props) {
  const { csrf } = useShared();
  const [state, setState] = useState<State>(first);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  const call = async (path: string, body?: unknown) => {
    const response = await fetch(path, {
      method: body === undefined ? "GET" : "POST", credentials: "same-origin",
      headers: body === undefined ? {} : { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || t("That didn't work. Try again in a moment."));
    setState(data as State);
  };
  const act = async (path: string, body: unknown) => {
    setBusy(true);
    try { await call(path, body); return true; }
    catch (e) { notify((e as Error).message); return false; }
    finally { setBusy(false); }
  };

  useEffect(() => {
    if (!state.working) return;
    const timer = setInterval(() => { void call(urls.state).catch(() => {}); }, 1500);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.working]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [state.turns.length, state.working]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim() || busy || state.working) return;
    if (await act(urls.send, { text })) setText("");
  };
  const closed = !!state.blocked || state.full;

  return (
    <>
      <PageHead title={t("Assistant")}>
        {state.turns.length > 0 && (
          <button type="button" className="button secondary" disabled={busy || state.working} onClick={() => act(urls.new, {})}>{t("New conversation")}</button>
        )}
      </PageHead>
      <p className="muted">{t("Ask about your own plans, or ask for a change: a stay, an event, a booking. Anything it changes shows under its answer with an Undo.")}</p>

      <div className="chat" aria-live="polite">
        {state.turns.length === 0 && !state.blocked && (
          <div className="chat-empty muted">
            <p>{t("For example:")}</p>
            <ul>
              <li>{t("Where am I in February, and who is nearby?")}</li>
              <li>{t("Add a week in Porto from 12 February.")}</li>
              <li>{t("What do I still need to sort out before my next trip?")}</li>
            </ul>
          </div>
        )}
        {state.turns.map((turn) => (
          <div key={turn.id} className="chat-turn">
            <div className="chat-asked"><Text text={turn.asked} /></div>
            <div className={`chat-reply ${turn.status}`}>
              {turn.status === "working" && <p className="muted">{t("Working on it…")}</p>}
              {turn.status === "failed" && <p className="chat-error">{turn.error}</p>}
              {turn.reply && <Text text={turn.reply} />}
              {turn.changes.length > 0 && (
                <ul className="chat-changes">
                  {turn.changes.map((c) => (
                    <li key={c.id} className={c.undone ? "undone" : ""}>
                      <span>{verb(c.action)}: {c.label}</span>
                      {c.undone ? <span className="muted small">{t("Undone")}</span> : (
                        <button type="button" className="link" disabled={busy} onClick={() => act(urls.undo.replace("/0/", `/${c.id}/`), {})}>{t("Undo")}</button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>

      {state.blocked ? (
        <p className="card">{state.blocked} <a href={urls.pricing}>{t("See the plans")}</a></p>
      ) : state.full ? (
        <p className="card">{t("This conversation has grown long. Start a new one to go on.")}</p>
      ) : null}
      <form className="chat-form" onSubmit={submit}>
        <label className="sr-only" htmlFor="chat-text">{t("Your question")}</label>
        <textarea id="chat-text" rows={2} maxLength={2000} value={text} disabled={closed} placeholder={t("Ask about your plans…")}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) void submit(e); }} />
        <button type="submit" className="button" disabled={closed || busy || state.working || !text.trim()}>{t("Send")}</button>
      </form>
      <p className="muted small">
        {t("Your question and what it looks up in your plans are sent to Anthropic's Claude to write the answer. It can be wrong: check dates before you rely on them.")}
        {state.usage >= 80 && <> {t("You have used {percent}% of this month's AI allowance.", { percent: state.usage })}</>}
      </p>
    </>
  );
}
