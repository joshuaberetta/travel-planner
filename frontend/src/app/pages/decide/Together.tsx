/* The owner's side of comparing with named people: exactly what they will
   see, who is asked, what each said, and stopping at once. */
import { Back, Dot } from "@/components/bits";
import type { DecisionHead } from "@/components/DecideTypes";
import { SharedOptions, type SharedView } from "@/components/SharedDecision";
import { Form, PostButton } from "@/lib/router";
import { t, tn } from "../../../i18n";

export const wide = true;

interface Props {
  decision: DecisionHead; preview: SharedView; url: string; most: number;
  with: { id: number; name: string; colour: string }[];
  preferences: { option_id: number; option: string; name: string; comment: string }[];
  suggestions: { id: number; title: string; note: string; by: string; status: string; status_label: string }[];
  can_ask: { id: number; name: string }[];
}

export default function Together(p: Props) {
  const waiting = p.suggestions.filter((s) => s.status === "open");
  const answered = p.suggestions.filter((s) => s.status !== "open");
  return (
    <div className="decide compare">
      <Back href={p.decision.url}>{p.decision.title}</Back>
      <h1>{t("Compare together")}</h1>
      <p className="lede">{t("Ask people you know what they think of these options. They can say which they'd go for and suggest one. Only you change, remove or choose options, and choosing makes stays for you alone.")}</p>

      <section className="card" aria-labelledby="who">
        <h2 id="who">{t("Who you're comparing with")}</h2>
        {p.with.length === 0 ? <p className="muted">{t("Nobody. This decision is yours alone.")}</p> : (
          <>
            <ul className="together-list">
              {p.with.map((u) => (
                <li key={u.id}><Dot colour={u.colour} /> {u.name}{" "}
                  <PostButton className="link" to={p.url} data={{ do: "stop", p: u.id }} danger confirm={t("Stop comparing with {name}? They can no longer open it, and what they said here is removed.", { name: u.name })}>{t("Stop")}</PostButton>
                </li>
              ))}
            </ul>
            <p><PostButton className="button secondary small" to={p.url} data={{ do: "stop" }} danger confirm={t("Stop comparing with everyone? Nobody else can open it, and what they said here is removed.")}>{t("Stop sharing with everyone")}</PostButton></p>
          </>
        )}
        {p.can_ask.length > 0 ? (
          <Form action={p.url} className="together-ask">
            <input type="hidden" name="do" value="invite" />
            <fieldset>
              <legend>{t("Ask someone")}</legend>
              {p.can_ask.map((u) => <label key={u.id} className="check"><input type="checkbox" name="p" value={u.id} /> {u.name}</label>)}
            </fieldset>
            <p className="muted small">{t("Look at what they will see, below, before you share.")}</p>
            <button type="submit" className="button">{t("Share with them")}</button>
          </Form>
        ) : p.with.length === 0 && <p className="muted small">{t("You can ask people you follow or who follow you.")}</p>}
      </section>

      {p.preferences.length > 0 && (
        <section className="card" aria-labelledby="said">
          <h2 id="said">{t("What they'd go for")}</h2>
          <ul className="together-list">
            {p.preferences.map((x, i) => <li key={i}><strong>{x.name}</strong>: {x.option}{x.comment && <> · <span className="muted">{x.comment}</span></>}</li>)}
          </ul>
        </section>
      )}

      {p.suggestions.length > 0 && (
        <section className="card" aria-labelledby="put">
          <h2 id="put">{t("Suggested to you")}</h2>
          <ul className="together-list">
            {waiting.map((s) => (
              <li key={s.id}>
                <strong>{s.title}</strong> <span className="muted">{s.by}{s.note && ` · ${s.note}`}</span>{" "}
                <PostButton className="button small" to={p.url} data={{ do: "take", id: s.id }}>{t("Add as an option")}</PostButton>{" "}
                <PostButton className="link" to={p.url} data={{ do: "decline", id: s.id }}>{t("No thanks")}</PostButton>
              </li>
            ))}
            {answered.map((s) => <li key={s.id} className="muted">{s.title} · {s.by} · {s.status_label}</li>)}
          </ul>
        </section>
      )}

      <section aria-labelledby="see">
        <h2 id="see">{t("Exactly what they see")}</h2>
        <p className="muted">
          {t("The question, its dates, and each option that isn't set aside: its name, route and dates.")}{" "}
          {tn("{n} option now.", "{n} options now.", p.preview.options.length)}
        </p>
        <p className="card shared-never"><strong>{t("Never shared:")}</strong> {t("your budget and costs, your notes, what matters to you and your ratings, research, the history, options you set aside, your other plans, and who else you asked.")}</p>
        <p className="dswitch-kicker">{p.preview.status_label} · {p.preview.dates}{p.preview.nights ? ` · ${tn("{n} night", "{n} nights", p.preview.nights)}` : ""}</p>
        <p><strong>{p.preview.title}</strong> <span className="muted">· {p.preview.by}</span></p>
        <SharedOptions view={p.preview} />
        <p className="muted small">{t("Each of them also sees how an option fits their own plans, worked out from their own data. You don't see that, and they don't see yours.")}</p>
      </section>
    </div>
  );
}
