/* The conversation with the assistant: one thread, the newest at the bottom,
   and the box to write the next message, with things from your plans attached. Used by the
   assistant's page and by the dock. */
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import { Globe } from "./Globe";
import { Markdown } from "./Markdown";
import { ask } from "../lib/ask";
import { scrollerOf, taps, useKeyboard, useStayAtEnd } from "@/lib/keyboard";
import { firstTime, wrote } from "@/lib/notice";
import { canSpeak, useSpeech } from "@/lib/speech";
import { useShared } from "@/lib/router";
import type { Assistant, Thing, Turn } from "@/lib/assistant";
import { locale, t } from "../../i18n";

const LINK = /(https?:\/\/[^\s<>"')\]]+)/g;

const KNOWS = "voice-explained";
const knows = () => { try { return localStorage.getItem(KNOWS) === "1"; } catch { return false; } };
const learn = () => { try { localStorage.setItem(KNOWS, "1"); } catch { /* asked again next time */ } };

/** What happens with what you ask, in full. */
const FULL = () => t("Your question and what it looks up in your plans are sent to an AI model to write the answer. It can be wrong: check dates before you rely on them.");

/** What the person wrote: plain, with links made clickable. */
function Text({ text }: { text: string }) {
  return (
    <>
      {text.split(/\n{2,}/).map((para, i) => (
        <p key={i} dir="auto">
          {para.split(LINK).map((part, j) => (j % 2 ? <a key={j} href={part}>{part.startsWith(`${location.origin}/`) ? part.slice(location.origin.length) : part}</a> : part))}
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

const ICONS: Record<string, string> = { stay: "pin", event: "calendar", booking: "ticket", trip: "case" };

/** "Today", "Yesterday" or the date, where the day changes. */
function dayOf(iso: string): string {
  const at = new Date(iso), now = new Date();
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 864e5);
  if (days === 0) return t("Today");
  if (days === 1) return t("Yesterday");
  return at.toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short", ...(at.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }) });
}

const same = (a: Thing, b: Thing) => a.kind === b.kind && a.id === b.id;

export function Chat({ assistant, things, about, compact, at, adding, by_hand, telling, told }: {
  assistant: Assistant;
  /** What can be attached; the dock leaves it out and it is fetched when asked for. */
  things?: Thing[];
  /** What the page being shown is about: offered as an attachment, already on. */
  about?: Thing | null;
  compact?: boolean;
  /** The message to open at, from a push or Home. */
  at?: number | null;
  /** Opened to add something. Another object is another opening. */
  adding?: { open: boolean };
  /** The forms, for whoever would rather fill one in. */
  by_hand?: { label: string; url: string }[];
  /** The notice about the AI, in full, was asked for; and closed again. */
  telling?: boolean;
  told?: () => void;
}) {
  const { state, busy, send, undo } = assistant;
  const [text, setText] = useState("");
  const [picked, setPicked] = useState<Thing[]>([]);
  const [withPage, setWithPage] = useState(true);
  const [choices, setChoices] = useState<Thing[] | null>(things ?? null);
  const [picking, setPicking] = useState(false);
  const { user } = useShared();
  const [add, setAdd] = useState(!!adding?.open);
  const speech = useSpeech((said) => setText(said.slice(0, 2000)));
  const [asking, setAsking] = useState(false);  // the line about the sound, before the first time
  const speaking = speech.state !== "off";
  const speak = () => {
    if (speaking) { speech.stop(); return; }
    if (!knows()) { setAsking(true); return; }
    speech.start(text);
  };
  const list = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLButtonElement>(null);
  /** How far the reader was from the end, and with which message on top. */
  const place = useRef<{ first?: number; left: number }>({ left: 0 });
  const box = useRef<HTMLTextAreaElement>(null);
  const [inside, setInside] = useState(false);  // the box or one of its buttons has the focus
  /** Where to open: at the message asked for, else the first one not read. */
  const goal = useRef<number | null | undefined>(at ?? state.unread);

  // Moving to another page offers that page instead.
  useEffect(() => { setWithPage(true); }, [about?.kind, about?.id]);
  useEffect(() => {
    setAdd(!!adding?.open);
    // Not on a phone, nor in a window as narrow: the page would open without its menu.
    if (adding?.open && !taps() && !matchMedia("(max-width: 760px)").matches) box.current?.focus();
  }, [adding]);
  const attached = [...(about && withPage ? [about] : []), ...picked.filter((p) => !about || !same(p, about))].slice(0, 5);

  // In the dock the messages scroll; on the assistant's own page its column on a phone, else the page.
  const scroller = () => (compact ? list.current : scrollerOf(list.current));
  const first = state.turns[0]?.id, last = state.turns[state.turns.length - 1];
  useLayoutEffect(() => {
    const el = scroller();
    // Older messages came in above: stay where one was reading.
    if (el && place.current.first !== undefined && first !== undefined && first < place.current.first) el.scrollTop = el.scrollHeight - place.current.left;
    place.current.first = first;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [first]);
  useEffect(() => {
    if (!state.turns.length) return; // nothing said yet: from the top
    const down = () => {
      const el = scroller(), to = goal.current && document.getElementById(`${compact ? "dock" : "chat"}-${goal.current}`);
      if (to) to.scrollIntoView({ block: "start" });
      else if (el) el.scrollTop = el.scrollHeight;
    };
    down();
    const timer = setTimeout(down, 60); // after the page has put itself at its top
    // Only when it opens: what comes next is at the end.
    const done = setTimeout(() => { goal.current = null; }, 200);
    return () => { clearTimeout(timer); clearTimeout(done); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [last?.id, last?.status, add]);
  const { older } = assistant;
  const further = () => {
    const el = scroller();
    if (el) place.current.left = el.scrollHeight - el.scrollTop;
    void older();
  };
  useEffect(() => {
    const button = top.current;
    if (!button) return;
    let watch: IntersectionObserver | undefined;
    // Not before the first scroll to the end.
    const timer = setTimeout(() => {
      watch = new IntersectionObserver((seen) => { if (seen.some((s) => s.isIntersecting)) further(); });
      watch.observe(button);
    }, 400);
    return () => { clearTimeout(timer); watch?.disconnect(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.more, older]);

  const remove = async (turn: Turn) => {
    if (await ask(t("Delete this message and its answer? This can't be undone. What it changed in your plans stays."), t("Delete"), true)) await assistant.remove(turn.id);
  };

  const me = user?.person ?? 0;
  const [newHere, setNewHere] = useState(() => firstTime(me));
  const [daily, setDaily] = useState(false);  // the short line, under the day's first message
  const said = async (words: string, context: Thing[], then?: () => void) => {
    if (!await send(words, context)) return;
    setDaily(wrote(me));
    setNewHere(false);
    then?.();
  };
  const submit = async (e: React.SyntheticEvent) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    speech.stop();
    await said(text, attached, () => { setText(""); setPicked([]); setWithPage(false); setPicking(false); setAdd(false); });
  };
  const pick = async () => {
    if (!choices) setChoices(await assistant.things().catch(() => []));
    setPicking((p) => !p);
  };
  const toggle = (thing: Thing) => {
    if (about && same(thing, about)) { setWithPage((on) => !on); return; }
    setPicked((old) => (old.some((o) => same(o, thing)) ? old.filter((o) => !same(o, thing)) : [...old, thing]));
  };
  const closed = !!state.blocked;
  // One row, until what is typed needs a second: then the text has the full width and the
  // buttons go under it. It stays so until the box is empty, so nothing moves while typing.
  const [long, setLong] = useState(false);
  const open = long && !!text;
  useKeyboard(box, inside);
  const foot = useRef<HTMLDivElement>(null);
  useStayAtEnd(foot);
  // Escape closes the attach list, wherever the focus is: a click on the plus
  // leaves it on the page. Heard first, so the panel around it stays open.
  useEffect(() => {
    if (!picking) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape") return;
      ev.stopPropagation();
      setPicking(false);
      box.current?.focus();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [picking]);
  const [turned, setTurned] = useState(0);  // the screen changed its size: a turned phone, the keyboard
  useEffect(() => {
    const again = () => setTurned((n) => n + 1);
    window.addEventListener("resize", again);
    window.visualViewport?.addEventListener("resize", again);
    return () => { window.removeEventListener("resize", again); window.visualViewport?.removeEventListener("resize", again); };
  }, []);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    // As tall as what is typed, to two fifths of what the keyboard leaves, and in the
    // dock a third of the dock, so the conversation keeps its room. Then it scrolls.
    const screen = (window.visualViewport?.height ?? window.innerHeight) * 0.4;
    const dock = compact ? (el.closest(".dock")?.clientHeight ?? 0) / 3 : 0;
    if (!text) setLong(false);
    else if (!open && el.scrollHeight > 1.6 * parseFloat(getComputedStyle(el).lineHeight) + 18) { setLong(true); return; }
    if (text) el.style.height = `${Math.min(el.scrollHeight, Math.round(dock ? Math.min(screen, dock) : screen))}px`;
  }, [text, open, turned, compact]);
  const empty = state.turns.length === 0;
  const waiting = state.turns.filter((turn) => turn.status === "waiting").length;

  const hand = by_hand && <p className="small chat-hand"><span className="muted">{t("Add it yourself")}</span>{by_hand.map((form) => <a key={form.url} href={form.url}>{form.label}</a>)}</p>;

  return (
    <div className={`chat-box${compact ? " compact" : ""}${add && empty ? " adding" : ""}`}>
      <div className="chat" aria-live="polite" ref={list}>
        {state.more && <button type="button" ref={top} className="link chat-older" onClick={further}>{t("Show earlier messages")}</button>}
        {empty && !state.blocked && !add && (
          <div className="chat-empty muted">
            <p>{t("Hello, I'm Vee. Ask me about your plans, or tell me what to add or change. Whatever I change shows under my answer with an Undo.")}</p>
            <ul>
              {[t("Add a week in Porto from 12 February."), t("Where am I in February, and who is nearby?"), user?.has_money ? t("What have I booked for my next trip?") : t("What do I still need to sort out before my next trip?")].map((example) => (
                <li key={example}><button type="button" className="chat-pill" onClick={() => { setText(example); box.current?.focus(); }}>{example}</button></li>
              ))}
            </ul>
            {hand}
          </div>
        )}
        {state.turns.map((turn, i) => (
          <Fragment key={turn.id}>
          {(i === 0 || dayOf(turn.at) !== dayOf(state.turns[i - 1].at)) && <p className="chat-day" role="separator">{dayOf(turn.at)}</p>}
          <div className="chat-turn" id={`${compact ? "dock" : "chat"}-${turn.id}`}>
            {!turn.notice && (
              <div className="chat-asked">
                <Text text={turn.asked} />
                {turn.context.length > 0 && <p className="chat-with">{turn.context.map((label) => <span key={label} className="chip"><Icon name="pin" />{label}</span>)}</p>}
              </div>
            )}
            <div className={`chat-reply ${turn.status}`}>
              {turn.status === "waiting" && <p className="muted chat-working">{t("Waiting for its turn")}</p>}
              {turn.status === "working" && <p className="muted chat-working under-way"><Globe thinking size={28} />{t("Working on it…")}</p>}
              {turn.status === "failed" && <p className="chat-error">{turn.error}</p>}
              {turn.status === "failed" && turn === last && !closed && (
                <button type="button" className="button secondary small" disabled={busy} onClick={() => { void assistant.again(turn.id); }}>{t("Ask again")}</button>
              )}
              {/* A notice holds names and titles as people wrote them: never as formatting or links. */}
              {turn.reply && (turn.notice ? turn.reply.split("\n\n").map((words, j) => <p key={j} dir="auto">{words}</p>) : <Markdown text={turn.reply} />)}
              {turn.items.length + (turn.links?.length ?? 0) > 0 && (
                <ul className="chat-cards">
                  {turn.items.map((item) => (
                    <li key={`${item.kind}${item.id}`}><a href={item.url}><Icon name={ICONS[item.kind] ?? "pin"} /><span><strong>{item.title}</strong>{item.when && <small>{item.when}</small>}</span></a></li>
                  ))}
                  {turn.links?.map((row) => (
                    <li key={row.url + row.title}><a href={row.url}><Icon name={row.icon || "page"} /><span><strong>{row.title}</strong>{row.when && <small>{row.when}</small>}</span></a></li>
                  ))}
                </ul>
              )}
              {turn.changes.length > 0 && (
                <ul className="chat-changes">
                  {turn.changes.map((c) => (
                    <li key={c.id} className={c.undone ? "undone" : ""}>
                      <span>{verb(c.action, c.kind)}: {c.url && !c.undone ? <a href={c.url}>{c.label}</a> : c.label}</span>
                      {c.undone ? <span className="muted small">{t("Undone")}</span> : (
                        <button type="button" className="link" disabled={busy} onClick={() => undo(c.id)}>{t("Undo")}</button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {turn === last && daily && <p className="muted small chat-daily">{t("Vee can make mistakes. Check dates before you rely on them.")}</p>}
            {turn === last && turn.replies.length > 0 && !closed && (
              <p className="chat-replies">
                {turn.replies.map((words) => <button key={words} type="button" className="chat-pill" disabled={busy} onClick={() => { void said(words, []); }}>{words}</button>)}
              </p>
            )}
            {turn.status !== "working" && (
              <button type="button" className="chat-delete" disabled={busy} aria-label={t("Delete this message")} title={t("Delete this message")} onClick={() => { void remove(turn); }}><Icon name="trash" /></button>
            )}
          </div>
          </Fragment>
        ))}
      </div>

      {state.blocked ? (
        <p className="card chat-note">{state.blocked}{state.more_on && <> <a href={state.more_on}>{t("See the plans")}</a></>}</p>
      ) : add && empty && (
        <div className="chat-add">
          <h2>{t("What would you like to add?")}</h2>
          <ul>
            {[t("Add a week in Porto from 12 February."), t("A concert in Lisbon on 3 May."), ...(user?.has_money ? [t("Dinner last night, 42 euros.")] : [])].map((example) => (
              <li key={example}><button type="button" className="chat-pill" onClick={() => { setText(example); box.current?.focus(); }}>{example}</button></li>
            ))}
          </ul>
          {hand}
        </div>
      )}
      {closed && hand}
      {empty && newHere && !closed && !telling && <p className="muted small chat-fine">{FULL()}</p>}
      <div className="chat-foot" ref={foot}>
      {telling && (
        <div className="card chat-note chat-told small" role="status">
          <p>{FULL()} <a href="/privacy/">{t("Privacy")}</a></p>
          <button type="button" className="chat-tool" aria-label={t("Close")} onClick={told}><Icon name="close" /></button>
        </div>
      )}
      <form className="chat-form" onSubmit={submit}>
        {picking && choices && (
          <ul className="chat-pick" aria-label={t("Attach from your plans")}>
            {choices.length === 0 && <li className="muted">{t("Nothing to attach yet: add a stay or a trip first.")}</li>}
            {choices.map((thing) => (
              <li key={`${thing.kind}${thing.id}`}>
                <label><input type="checkbox" checked={attached.some((o) => same(o, thing))} onChange={() => toggle(thing)} /> {thing.label} <span className="muted small">{thing.kind === "trip" ? t("Trip") : t("Stay")}</span></label>
              </li>
            ))}
            {!empty && hand && <li>{hand}</li>}
          </ul>
        )}
        {/* A press on a button here leaves the focus where it is: the box keeps its shape under the finger. */}
        <div className={`chat-field${open ? " open" : ""}`}
          onFocus={() => setInside(true)}
          onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setInside(false); }}
          onMouseDown={(e) => { if (e.target instanceof Element && e.target.closest("button")) e.preventDefault(); }}
          onClick={(e) => { if (e.target === e.currentTarget) box.current?.focus(); }}>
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
          <label className="sr-only" htmlFor={compact ? "dock-text" : "chat-text"}>{t("Your question")}</label>
          <textarea id={compact ? "dock-text" : "chat-text"} ref={box} rows={1} maxLength={2000} value={text} disabled={closed} placeholder={t("Ask or add anything")}
            onChange={(e) => { speech.stop(); setText(e.target.value); }}
            onKeyDown={(e) => { if (e.key === "Escape" && speaking) { e.stopPropagation(); speech.cancel(); return; } if (e.key === "Enter" && !e.shiftKey) void submit(e); }} />
          <button type="button" className="chat-tool chat-attach" aria-expanded={picking} aria-label={t("Attach from your plans")} title={t("Attach from your plans")} disabled={closed} onClick={pick}><Icon name="plus" /></button>
          {user?.voice && canSpeak() && (
            <button type="button" className={`chat-tool chat-mic${speaking ? " on" : ""}`} disabled={closed} aria-pressed={speaking} onClick={speak}
              aria-label={speaking ? t("Stop listening") : t("Speak your message")} title={speaking ? t("Stop listening") : t("Speak your message")}><Icon name="mic" /></button>
          )}
          <button type="submit" className="chat-tool chat-send" aria-label={t("Send")} title={t("Send")} disabled={closed || busy || waiting > 2 || !text.trim()}><Icon name="up" /></button>
        </div>
      </form>
      <div className="chat-voice small" role="status">
        {speech.state === "starting" && <>{t("Waiting for the microphone…")} <button type="button" className="link" onClick={speech.cancel}>{t("Cancel")}</button></>}
        {speech.state === "listening" && <>{t("Listening. Nothing is sent until you press Send.")} <button type="button" className="link" onClick={speech.cancel}>{t("Cancel")}</button></>}
        {speech.trouble === "refused" && t("The microphone is blocked for this site. Allow it in your browser's settings for this page, then try again.")}
        {speech.trouble === "failed" && t("Listening didn't start here. Your phone's keyboard has a microphone of its own that works in this box.")}
        {speech.trouble === "silent" && t("I didn't hear anything. Try again, or type.")}
      </div>
      {asking && (
        <div className="card chat-note small">
          <p>{t("Your browser turns what you say into words. Some browsers send the sound to their maker, such as Apple or Google, to do that. Vagemo never gets the sound, only the words you send.")}</p>
          <button type="button" className="button small" autoFocus onClick={() => { learn(); setAsking(false); speech.start(text); }}>{t("Start speaking")}</button>{" "}
          <button type="button" className="link" onClick={() => setAsking(false)}>{t("Not now")}</button>
        </div>
      )}
      {state.usage >= 80 && <p className="muted small chat-fine">{t("You have used {percent}% of this month's AI allowance.", { percent: state.usage })}</p>}
      </div>
    </div>
  );
}
