/* The Feed tab of a group trip: messages and notes of changes, oldest first,
   with the box to write in kept in reach at the bottom. */
import { useEffect, useMemo, useRef, useState } from "react";
import { FormErrors, type DjangoForm } from "./Form";
import { type Author, Avatar, type Me, type Member, Said, useFormReset } from "./GroupBits";
import { BlockButton, type Together } from "@/components/BlockButton";
import { Icon } from "./Icon";
import { LogoMark } from "./LogoMark";
import { finds } from "./plansview";
import { Form, PostButton, reload } from "../lib/router";
import { T, t } from "../../i18n";

/** What hangs under an answer from the assistant. */
interface Ask {
  id: number; status: "working" | "done" | "failed";
  made: { n: number; kind: string; label: string; undone: boolean; can_undo: boolean }[];
  proposals: { id: number; summary: string; status: "open" | "approved" | "declined"; by: string; can_decide: boolean; approver: string }[];
}
export interface FeedAssistant { available: boolean; on: boolean; agreed: boolean; can_switch: boolean; working: boolean }

export interface Message {
  id: number; kind: "message" | "change" | "bot"; ask: Ask | null; author: Author | null; vee?: boolean; mine: boolean; body: string; deleted: boolean; when: string;
  can_delete: boolean; can_report: boolean; reported: boolean; can_reply: boolean; replies: Message[];
  /** Whether its author is still here with you, and whether here is a trip or a pot. */
  together?: Together;
}

function Menu({ m, to }: { m: Message; to: string }) {
  if (!m.can_delete && !m.can_report && (m.mine || !m.author)) return null;
  return (
    <details className="g-menu">
      <summary aria-label={t("More about this message")}><span aria-hidden="true">···</span></summary>
      <div className="g-menu-list">
        {m.can_delete && <PostButton to={to} data={{ do: "message_delete", id: m.id }} danger confirm={t("Delete this message for everyone?")}>{t("Delete")}</PostButton>}
        {m.can_report && <PostButton to={to} data={{ do: "message_report", id: m.id }} confirm={t("Report this message to the people who run the site?")}>{t("Report")}</PostButton>}
        {m.reported && <span className="muted">{t("Reported")}</span>}
        {!m.mine && m.author && (
          <BlockButton to={to} data={{ do: "block", message: m.id }} name={m.author.name} together={m.together ?? ""}>
            <T text="Block {name}" name={m.author.name} />
          </BlockButton>
        )}
      </div>
    </details>
  );
}

/** An answer from the assistant: its words, what it added, and what it proposes. */
function Answer({ m, to }: { m: Message; to: string }) {
  const ask = m.ask;
  return (
    <div className="g-msg bot">
      <span className="g-avatar small bot" aria-hidden="true"><Icon name="chat" /></span>
      <div className="g-msg-main">
        <div className="g-msg-head"><b>Vee</b> <span className="muted small">{t("assistant")} · {m.when}</span></div>
        {ask?.status === "working" ? <div className="muted small under-way" role="status"><LogoMark working size={20} />{t("Working on it…")}</div> : <Said text={m.body} handles={new Set()} />}
        {ask && ask.made.length > 0 && (
          <ul className="g-made small">
            {ask.made.map((item) => (
              <li key={item.n} className={item.undone ? "undone" : ""}>
                <span>{item.kind === "task" ? t("Added the task “{label}”", { label: item.label }) : t("Added the idea “{label}”", { label: item.label })}</span>
                {item.undone ? <span className="muted">{t("Undone")}</span>
                  : item.can_undo && <PostButton to={to} data={{ do: "assistant_undo", id: ask.id, n: item.n }} className="link">{t("Undo")}</PostButton>}
              </li>
            ))}
          </ul>
        )}
        {ask && ask.proposals.length > 0 && (
          <ul className="g-proposals">
            {ask.proposals.map((p) => (
              <li key={p.id} className={p.status}>
                <span className="g-proposal-text"><span className="pill">{t("Proposal")}</span> {p.summary}</span>
                {p.status === "open" ? (p.can_decide && (
                  <span className="g-proposal-act">
                    {p.approver ? <span className="muted small">{p.approver}</span>
                      : <PostButton to={to} data={{ do: "proposal_approve", id: p.id }} className="button small">{t("Approve")}</PostButton>}
                    <PostButton to={to} data={{ do: "proposal_decline", id: p.id }} className="link muted">{t("Decline")}</PostButton>
                  </span>
                )) : (
                  <span className="muted small">
                    {p.status === "approved" ? t("Approved by {name}", { name: p.by || t("Someone") }) : t("Declined by {name}", { name: p.by || t("Someone") })}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function Bubble({ m, to, handles, onReply }: { m: Message; to: string; handles: Set<string>; onReply?: () => void }) {
  const name = m.author?.name ?? t("Someone who left");
  return (
    <div className={`g-msg${m.mine ? " mine" : ""}`}>
      <Avatar who={m.author} small />
      <div className="g-msg-main">
        <div className="g-msg-head">
          <b>{m.mine ? t("You") : name}</b> <span className="muted small">{m.when}</span>
          <Menu m={m} to={to} />
        </div>
        {m.deleted ? <div className="muted small g-gone">{t("Message deleted")}</div> : <Said text={m.body} handles={handles} />}
        {onReply && !m.deleted && <button type="button" className="link small g-reply" onClick={onReply}>{t("Reply")}</button>}
      </div>
    </div>
  );
}

export function GroupFeed({ messages, assistant, members, me, to, form }: {
  messages: Message[]; assistant: FeedAssistant; members: Member[]; me: Me; to: string; form: DjangoForm | null;
}) {
  const handles = useMemo(() => new Set(members.flatMap((m) => [m.handle.toLowerCase(), m.name.split(" ")[0].toLowerCase()])), [members]);
  const [replyTo, setReplyTo] = useState<Message | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const last = messages.at(-1);
  const stamp = `${messages.length}:${last?.id ?? 0}:${last?.replies.length ?? 0}:${assistant.working}`;

  // While the assistant is answering, look again every couple of seconds.
  useEffect(() => {
    if (!assistant.working) return;
    const timer = setInterval(() => { void reload(); }, 2500);
    return () => clearInterval(timer);
  }, [assistant.working]);
  const seen = useRef("");

  // Open at the newest message, and follow new ones while you're near the bottom.
  useEffect(() => {
    const first = seen.current === "";
    const near = innerHeight + scrollY > document.documentElement.scrollHeight - 320;
    if (first || near) end.current?.scrollIntoView({ block: "end", behavior: first ? "instant" : "smooth" });
    seen.current = stamp;
  }, [stamp]);

  const reply = (m: Message) => { setReplyTo(m); box.current?.focus(); };

  return (
    <section className="g-feed">
      {messages.length === 0 && <p className="empty">{t("Nothing here yet. Say hello, or ask who's booking what.")}</p>}
      <ol className="g-stream">
        {messages.map((m) => m.kind === "change" ? (
          <li key={m.id} className="g-change small muted">
            <span>{!m.vee && <><b>{m.author?.name ?? t("Someone")}</b>{" "}</>}{m.body}</span> <span>{m.when}</span>
          </li>
        ) : (
          <li key={m.id} className="g-thread">
            <Bubble m={m} to={to} handles={handles} onReply={m.can_reply ? () => reply(m) : undefined} />
            {m.replies.length > 0 && (
              <ol className="g-replies">
                {m.replies.map((r) => <li key={r.id}>{r.kind === "bot" ? <Answer m={r} to={to} /> : <Bubble m={r} to={to} handles={handles} />}</li>)}
              </ol>
            )}
          </li>
        ))}
      </ol>
      <div ref={end} className="g-end" />
      {form ? <Composer form={form} to={to} members={members} replyTo={replyTo} clearReply={() => setReplyTo(null)} box={box} />
        : <p className="muted small g-readonly">{t("You're on this trip as view-only, so you can read the feed but not write in it.")}</p>}
      {assistant.available && (assistant.on || assistant.can_switch) && (
        <p className="muted small g-feed-foot g-feed-assistant">
          {!assistant.on ? t("The assistant is switched off for this trip.")
            : assistant.agreed ? t("Write @Vee to ask the assistant. It reads the trip and recent messages only when called, and its answer is posted here for everyone.")
            : t("This trip has an assistant: write @Vee to ask it. Before it answers you, agree to it reading what you write here.")}{" "}
          {assistant.on && !assistant.agreed && form && <PostButton to={to} data={{ do: "assistant_agree", on: 1 }} className="link">{t("I agree")}</PostButton>}
          {assistant.on && assistant.agreed && <PostButton to={to} data={{ do: "assistant_agree", on: 0 }} className="link">{t("Stop it reading my messages")}</PostButton>}
          {assistant.can_switch && <>{" "}<PostButton to={to} data={{ do: "assistant_switch", on: assistant.on ? 0 : 1 }} className="link">{assistant.on ? t("Switch it off for this trip") : t("Switch it on")}</PostButton></>}
        </p>
      )}
      <p className="muted small g-feed-foot">
        {t("Everyone on the trip can read this. No private messages.")}{" "}
        <PostButton to={to} data={{ do: "mute", on: me.muted ? 0 : 1 }} className="link">{me.muted ? t("Turn mention emails back on") : t("Mute emails for this trip")}</PostButton>
      </p>
    </section>
  );
}

/** The name being written after an "@" at the end of this text, or null. */
export const typing = (text: string) => text.match(/(?:^|\s)@([^\s@]{0,30})$/)?.[1] ?? null;

function Composer({ form, to, members, replyTo, clearReply, box }: {
  form: DjangoForm; to: string; members: Member[]; replyTo: Message | null; clearReply: () => void;
  box: React.RefObject<HTMLTextAreaElement | null>;
}) {
  const reset = useFormReset(form);
  // What is typed after an "@", up to the cursor; null while no name is being written.
  const [asked, setAsked] = useState<string | null>(null);
  useEffect(() => { clearReply(); setAsked(null); }, [reset.key]);  // eslint-disable-line react-hooks/exhaustive-deps
  const others = members.filter((m) => !m.you);
  const body = form.fields.body;
  const names = asked === null ? [] : others.filter((m) => finds(asked, `${m.handle} ${m.name}`)).slice(0, 6);
  const look = (el: HTMLTextAreaElement) => setAsked(typing(el.value.slice(0, el.selectionStart)));
  /** Puts the name in where "@" was typed, or starts one at the end. */
  const mention = (handle: string) => {
    const el = box.current;
    if (!el) return;
    const at = el.selectionStart, before = el.value.slice(0, at).replace(/@[^\s@]*$/, "");
    el.setRangeText(`@${handle} `, before.length, at, "end");
    setAsked(null);
    el.focus();
  };
  const start = () => {
    const el = box.current;
    if (!el) return;
    if (asked !== null) { setAsked(null); el.focus(); return; }
    el.setRangeText(`${el.value.slice(0, el.selectionStart).match(/\S$/) ? " " : ""}@`, el.selectionStart, el.selectionEnd, "end");
    el.focus();
    look(el);
  };
  return (
    <Form action={to} keepScroll className="g-composer" key={reset.key} onSubmitCapture={reset.onSubmitCapture}>
      <input type="hidden" name="do" value="post" />
      {replyTo && <input type="hidden" name="msg-parent" value={replyTo.id} />}
      <FormErrors form={form} />
      {body.errors.map((e) => <p key={e} className="error small">{e}</p>)}
      {replyTo && (
        <div className="g-replying small">
          <span>{replyTo.mine ? t("Replying to yourself") : replyTo.author ? <T text="Replying to <b>{name}</b>" b={<b />} name={replyTo.author.name} /> : t("Replying to a message")}</span>
          <button type="button" className="link" onClick={clearReply}>{t("Cancel")}</button>
        </div>
      )}
      {names.length > 0 && (
        <div className="g-names chips" role="group" aria-label={t("Mention someone")}>
          {names.map((m) => <button key={m.id} type="button" className="chip" onClick={() => mention(m.handle)}>@{m.handle}</button>)}
        </div>
      )}
      <div className="g-composer-row">
        {others.length > 0 && (
          <button type="button" className="g-at" aria-pressed={asked !== null} aria-label={t("Mention someone")} title={t("Mention someone: they get an email")} onClick={start}>@</button>
        )}
        <textarea ref={box} name={body.html_name} rows={1} required maxLength={4000} defaultValue={String(body.value ?? "")}
          placeholder={replyTo ? t("Write a reply…") : t("Write to the group…")} aria-label={t("Message")}
          onSelect={(ev) => look(ev.currentTarget)}
          onInput={(ev) => { const el = ev.currentTarget; look(el); el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 160)}px`; }}
          onKeyDown={(ev) => {
            if (names.length > 0 && ev.key === "Escape") { ev.preventDefault(); setAsked(null); return; }
            if (names.length > 0 && asked && ev.key === "Tab" && !ev.shiftKey) { ev.preventDefault(); mention(names[0].handle); return; }
            if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) ev.currentTarget.form?.requestSubmit();
          }} />
        <button type="submit" className="button g-send" aria-label={t("Send")}><Icon name="chevron" className="up" /></button>
      </div>
    </Form>
  );
}
