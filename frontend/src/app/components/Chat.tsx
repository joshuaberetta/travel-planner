/* A conversation with the assistant: the questions and answers, and the box
   to ask the next one, with things from your plans attached. Used by the
   assistant's page and by the dock. */
import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import type { Assistant, Thing } from "@/lib/assistant";
import { t } from "../../i18n";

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

function verb(action: string, kind: string) {
  if (kind === "preference") return action === "delete" ? t("No longer your pick") : t("Your pick");
  if (action === "create") return t("Added");
  if (action === "delete") return t("Deleted");
  return t("Changed");
}

const same = (a: Thing, b: Thing) => a.kind === b.kind && a.id === b.id;

export function Chat({ assistant, things, about, compact }: {
  assistant: Assistant;
  /** What can be attached; the dock leaves it out and it is fetched when asked for. */
  things?: Thing[];
  /** What the page being shown is about: offered as an attachment, already on. */
  about?: Thing | null;
  compact?: boolean;
}) {
  const { state, busy, send, undo } = assistant;
  const [text, setText] = useState("");
  const [picked, setPicked] = useState<Thing[]>([]);
  const [withPage, setWithPage] = useState(true);
  const [choices, setChoices] = useState<Thing[] | null>(things ?? null);
  const [picking, setPicking] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  // Moving to another page offers that page instead.
  useEffect(() => { setWithPage(true); }, [about?.kind, about?.id]);
  const attached = [...(about && withPage ? [about] : []), ...picked.filter((p) => !about || !same(p, about))].slice(0, 5);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [state.turns.length, state.working, state.chat]);

  const submit = async (e: React.SyntheticEvent) => {
    e.preventDefault();
    if (!text.trim() || busy || state.working) return;
    if (await send(text, attached)) { setText(""); setPicked([]); setWithPage(false); setPicking(false); }
  };
  const pick = async () => {
    if (!choices) setChoices(await assistant.things().catch(() => []));
    setPicking((p) => !p);
  };
  const toggle = (thing: Thing) => {
    if (about && same(thing, about)) { setWithPage((on) => !on); return; }
    setPicked((old) => (old.some((o) => same(o, thing)) ? old.filter((o) => !same(o, thing)) : [...old, thing]));
  };
  const closed = !!state.blocked || state.full;

  return (
    <div className={compact ? "chat-box compact" : "chat-box"}>
      <div className="chat" aria-live="polite">
        {state.turns.length === 0 && !state.blocked && (
          <div className="chat-empty muted">
            <p>{t("Ask about your own plans, or ask for a change: a stay, an event, a booking. Anything it changes shows under its answer with an Undo.")}</p>
            <ul>
              {[t("Where am I in February, and who is nearby?"), t("Add a week in Porto from 12 February."), t("What do I still need to sort out before my next trip?")].map((example) => (
                <li key={example}><button type="button" className="link" onClick={() => { setText(example); box.current?.focus(); }}>{example}</button></li>
              ))}
            </ul>
          </div>
        )}
        {state.turns.map((turn) => (
          <div key={turn.id} className="chat-turn">
            <div className="chat-asked">
              <Text text={turn.asked} />
              {turn.context.length > 0 && <p className="chat-with">{turn.context.map((label) => <span key={label} className="chip"><Icon name="pin" />{label}</span>)}</p>}
            </div>
            <div className={`chat-reply ${turn.status}`}>
              {turn.status === "working" && <p className="muted chat-working">{t("Working on it…")}</p>}
              {turn.status === "failed" && <p className="chat-error">{turn.error}</p>}
              {turn.status === "failed" && turn === state.turns[state.turns.length - 1] && !closed && (
                <button type="button" className="secondary" disabled={busy} onClick={() => { void assistant.again(turn.id); }}>{t("Ask again")}</button>
              )}
              {turn.reply && <Text text={turn.reply} />}
              {turn.changes.length > 0 && (
                <ul className="chat-changes">
                  {turn.changes.map((c) => (
                    <li key={c.id} className={c.undone ? "undone" : ""}>
                      <span>{verb(c.action, c.kind)}: {c.label}</span>
                      {c.undone ? <span className="muted small">{t("Undone")}</span> : (
                        <button type="button" className="link" disabled={busy} onClick={() => undo(c.id)}>{t("Undo")}</button>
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
        <p className="card chat-note">{state.blocked} <a href="/pricing/">{t("See the plans")}</a></p>
      ) : state.full ? (
        <p className="card chat-note">{t("This conversation has grown long. Start a new one to go on.")}</p>
      ) : null}
      <form className="chat-form" onSubmit={submit}>
        {attached.length > 0 && (
          <p className="chat-attached">
            {attached.map((thing) => (
              <span key={`${thing.kind}${thing.id}`} className="chip">
                <Icon name="pin" />{thing.label}
                <button type="button" aria-label={t("Remove {label}", { label: thing.label })} onClick={() => toggle(thing)}><Icon name="close" /></button>
              </span>
            ))}
          </p>
        )}
        {picking && choices && (
          <ul className="chat-pick" aria-label={t("Attach from your plans")}>
            {choices.length === 0 && <li className="muted">{t("Nothing to attach yet: add a stay or a trip first.")}</li>}
            {choices.map((thing) => (
              <li key={`${thing.kind}${thing.id}`}>
                <label><input type="checkbox" checked={attached.some((o) => same(o, thing))} onChange={() => toggle(thing)} /> {thing.label} <span className="muted small">{thing.kind === "trip" ? t("Trip") : t("Stay")}</span></label>
              </li>
            ))}
          </ul>
        )}
        <div className="chat-row">
          <button type="button" className="chat-attach" aria-expanded={picking} aria-label={t("Attach from your plans")} title={t("Attach from your plans")} disabled={closed} onClick={pick}><Icon name="plus" /></button>
          <label className="sr-only" htmlFor={compact ? "dock-text" : "chat-text"}>{t("Your question")}</label>
          <textarea id={compact ? "dock-text" : "chat-text"} ref={box} rows={compact ? 1 : 2} maxLength={2000} value={text} disabled={closed} placeholder={t("Ask about your plans…")}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) void submit(e); }} />
          <button type="submit" className="button" disabled={closed || busy || state.working || !text.trim()}>{t("Send")}</button>
        </div>
      </form>
      <p className="muted small chat-fine">
        {t("Your question and what it looks up in your plans are sent to an AI model to write the answer. It can be wrong: check dates before you rely on them.")}
        {state.usage >= 80 && <> {t("You have used {percent}% of this month's AI allowance.", { percent: state.usage })}</>}
      </p>
    </div>
  );
}
