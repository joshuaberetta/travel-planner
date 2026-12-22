/* The Feed tab of a group trip: messages and notes of changes, oldest first,
   with the box to write in kept in reach at the bottom. */
import { useEffect, useMemo, useRef, useState } from "react";
import { FormErrors, type DjangoForm } from "./Form";
import { type Author, Avatar, type Me, type Member, Said, useFormReset } from "./GroupBits";
import { Icon } from "./Icon";
import { Form, PostButton } from "../lib/router";
import { T, t } from "../../i18n";

export interface Message {
  id: number; kind: "message" | "change"; author: Author | null; mine: boolean; body: string; deleted: boolean; when: string;
  can_delete: boolean; can_report: boolean; reported: boolean; can_reply: boolean; replies: Message[];
}

function Menu({ m, to }: { m: Message; to: string }) {
  if (!m.can_delete && !m.can_report && (m.mine || !m.author)) return null;
  return (
    <details className="g-menu">
      <summary aria-label={t("More about this message")}><span aria-hidden="true">···</span></summary>
      <div className="g-menu-list">
        {m.can_delete && <PostButton to={to} data={{ do: "message_delete", id: m.id }} confirm={t("Delete this message for everyone?")}>{t("Delete")}</PostButton>}
        {m.can_report && <PostButton to={to} data={{ do: "message_report", id: m.id }} confirm={t("Report this message to the people who run the site?")}>{t("Report")}</PostButton>}
        {m.reported && <span className="muted">{t("Reported")}</span>}
        {!m.mine && m.author && (
          <PostButton to={to} data={{ do: "block", message: m.id }}
            confirm={t("Block {name}? You won't see what they write on any trip, and they can't invite you. They aren't told.", { name: m.author.name })}>
            <T text="Block {name}" name={m.author.name} />
          </PostButton>
        )}
      </div>
    </details>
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

export function GroupFeed({ messages, members, me, to, form }: {
  messages: Message[]; members: Member[]; me: Me; to: string; form: DjangoForm | null;
}) {
  const handles = useMemo(() => new Set(members.flatMap((m) => [m.handle.toLowerCase(), m.name.split(" ")[0].toLowerCase()])), [members]);
  const [replyTo, setReplyTo] = useState<Message | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const last = messages.at(-1);
  const stamp = `${messages.length}:${last?.id ?? 0}:${last?.replies.length ?? 0}`;
  const seen = useRef("");

  // Open at the newest message, and follow new ones while you're near the bottom.
  useEffect(() => {
    const first = seen.current === "";
    const near = innerHeight + scrollY > document.documentElement.scrollHeight - 320;
    if (first || near) end.current?.scrollIntoView({ block: "end", behavior: first ? "instant" : "smooth" });
    seen.current = stamp;
  }, [stamp]);

  const reply = (m: Message) => { setReplyTo(m); box.current?.focus(); };
  const mention = (handle: string) => {
    const el = box.current;
    if (!el) return;
    el.value = `${el.value}${el.value && !/\s$/.test(el.value) ? " " : ""}@${handle} `;
    el.focus();
  };

  return (
    <section className="g-feed">
      {messages.length === 0 && <p className="empty">{t("Nothing here yet. Say hello, or ask who's booking what.")}</p>}
      <ol className="g-stream">
        {messages.map((m) => m.kind === "change" ? (
          <li key={m.id} className="g-change small muted">
            <span><b>{m.author?.name ?? t("Someone")}</b> {m.body}</span> <span>{m.when}</span>
          </li>
        ) : (
          <li key={m.id} className="g-thread">
            <Bubble m={m} to={to} handles={handles} onReply={m.can_reply ? () => reply(m) : undefined} />
            {m.replies.length > 0 && (
              <ol className="g-replies">
                {m.replies.map((r) => <li key={r.id}><Bubble m={r} to={to} handles={handles} /></li>)}
              </ol>
            )}
          </li>
        ))}
      </ol>
      <div ref={end} className="g-end" />
      {form ? <Composer form={form} to={to} members={members} replyTo={replyTo} clearReply={() => setReplyTo(null)} box={box} mention={mention} />
        : <p className="muted small g-readonly">{t("You're on this trip as view-only, so you can read the feed but not write in it.")}</p>}
      <p className="muted small g-feed-foot">
        {t("Everyone on the trip can read this. No private messages.")}{" "}
        <PostButton to={to} data={{ do: "mute", on: me.muted ? 0 : 1 }} className="link">{me.muted ? t("Turn mention emails back on") : t("Mute emails for this trip")}</PostButton>
      </p>
    </section>
  );
}

function Composer({ form, to, members, replyTo, clearReply, box, mention }: {
  form: DjangoForm; to: string; members: Member[]; replyTo: Message | null; clearReply: () => void;
  box: React.RefObject<HTMLTextAreaElement | null>; mention: (handle: string) => void;
}) {
  const reset = useFormReset(form);
  const [names, setNames] = useState(false);
  useEffect(() => { clearReply(); setNames(false); }, [reset.key]);  // eslint-disable-line react-hooks/exhaustive-deps
  const others = members.filter((m) => !m.you);
  const body = form.fields.body;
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
      {names && (
        <div className="g-names chips">
          {others.map((m) => <button key={m.id} type="button" className="chip" onClick={() => mention(m.handle)}>@{m.handle}</button>)}
        </div>
      )}
      <div className="g-composer-row">
        {others.length > 0 && (
          <button type="button" className="g-at" aria-pressed={names} aria-label={t("Mention someone")} title={t("Mention someone: they get an email")} onClick={() => setNames(!names)}>@</button>
        )}
        <textarea ref={box} name={body.html_name} rows={1} required maxLength={4000} defaultValue={String(body.value ?? "")}
          placeholder={replyTo ? t("Write a reply…") : t("Write to the group…")} aria-label={t("Message")}
          onInput={(ev) => { const el = ev.currentTarget; el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 160)}px`; }}
          onKeyDown={(ev) => { if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) ev.currentTarget.form?.requestSubmit(); }} />
        <button type="submit" className="button g-send" aria-label={t("Send")}><Icon name="chevron" className="up" /></button>
      </div>
    </Form>
  );
}
