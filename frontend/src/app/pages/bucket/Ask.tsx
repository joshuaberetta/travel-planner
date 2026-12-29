/* Ask for ideas: write what you're dreaming about, get a few adventures
   to put on the bucket list. A paid feature; everyone sees what it does. */
import { useEffect, useRef, useState } from "react";
import { type Assistant, Months, Usage } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { LogoMark } from "@/components/LogoMark";
import { Locked, PageHead, Prose } from "@/components/bits";
import { Form, PostButton, reload } from "@/lib/router";
import { t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Option { index: number; title: string; place: string; country: string; why: string; months: number[]; days: number; budget: string; added: boolean }
interface Idea { id: number; text: string; status: "pending" | "ok" | "failed"; reply: string; options: Option[]; state_url: string }
interface Props { thread: Idea[]; assistant: Assistant; urls: { list: string; pricing: string } }

export default function Ask({ thread, assistant, urls }: Props) {
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  // Once it is in the thread it is gone from the box, so that a second press
  // doesn't ask, and pay, again.
  const asked = thread[thread.length - 1]?.id;
  useEffect(() => { setText(""); }, [asked]);
  const waiting = thread.find((i) => i.status === "pending");
  const examples = [
    t("A motorbike trip somewhere in the world. I have two weeks and about $3,000."),
    t("A long walk with huts, not too hard, in September."),
    t("Somewhere to learn to sail with a friend, a week, in Europe."),
  ];

  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [thread.length]);
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => {
      void fetch(waiting.state_url, { headers: { Accept: "application/json" } })
        .then((r) => (r.ok ? r.json() : null))
        .then((s: { status?: string } | null) => { if (s && s.status !== "pending") reload(); })
        .catch(() => undefined);
    }, 2500);
    return () => clearInterval(timer);
  }, [waiting]);

  const can = assistant.on && assistant.has && !assistant.blocked;
  return (
    <div className="bucket bl-ask">
      <PageHead title={t("Ask for ideas")} />
      <p className="muted">{t("Say what you're dreaming about, as loosely as you like: the kind of trip, how long you have, a budget. You get a few adventures to put on your bucket list.")}</p>

      {thread.length === 0 && (
        <ul className="bl-examples">
          {examples.map((e) => <li key={e}><button type="button" className="bl-example" onClick={() => setText(e)} disabled={!can}>“{e}”</button></li>)}
        </ul>
      )}

      <ol className="bl-thread">
        {thread.map((idea) => (
          <li key={idea.id}>
            <p className="bl-said" dir="auto">{idea.text}</p>
            {idea.status !== "pending" && (
              <PostButton to="" data={{ do: "delete", id: String(idea.id) }} className="link muted small bl-forget" danger
                confirm={t("Delete this question and its ideas? Adventures you added from it stay on your list.")}>{t("Delete")}</PostButton>
            )}
            {idea.status === "pending" && <p className="muted under-way" role="status"><LogoMark working size={22} />{t("Thinking…")}</p>}
            {idea.status === "failed" && <p className="error small">{t("That one didn't come back. Ask again.")}</p>}
            {idea.status === "ok" && (
              <div className="bl-answer">
                {idea.reply && <Prose text={idea.reply} />}
                <ul className="bl-options">
                  {idea.options.map((o) => (
                    <li key={o.index} className="card">
                      <h3>{o.title}</h3>
                      <p className="bl-meta">
                        {o.place && <span><Icon name="pin" />{o.place}</span>}
                        {o.days > 0 && <span>{tn("about {n} day", "about {n} days", o.days)}</span>}
                        {o.budget && <span>{o.budget}</span>}
                      </p>
                      <Months months={o.months} />
                      <p className="small">{o.why}</p>
                      {o.added
                        ? <p className="bl-yes small"><Icon name="tick" />{t("On your bucket list")}</p>
                        : <PostButton to="" data={{ do: "add", id: String(idea.id), index: String(o.index) }} className="button secondary small"><Icon name="plus" /> {t("Add to my bucket list")}</PostButton>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </li>
        ))}
      </ol>
      <div ref={end} />

      {!assistant.on ? <p className="muted">{t("The assistant isn't set up on this server.")}</p>
        : !assistant.has ? <Locked>{t("Ideas and research from the assistant are part of Plus. The bucket list itself is free.")}</Locked>
          : (
            <Form className="card form bl-askform">
              <label>{t("What are you dreaming about?")}
                <textarea name="text" rows={3} maxLength={1000} required value={text} onChange={(e) => setText(e.target.value)} disabled={!can || !!waiting} />
              </label>
              {assistant.blocked && <p className="error small">{assistant.blocked}</p>}
              <div className="form-actions"><button type="submit" className="button" disabled={!can || !!waiting}>{t("Ask")}</button></div>
              <Usage assistant={assistant} pricing={urls.pricing} />
            </Form>
          )}
      <p className="muted small">{t("Ideas come from what the assistant knows, without looking anything up, so check them. Adding one to your list asks for research on it, with sources. What is sent: what you write here, the titles on your list, and your currency. Not your name or your friends.")}</p>
    </div>
  );
}
