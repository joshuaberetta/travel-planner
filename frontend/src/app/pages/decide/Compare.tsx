/* Options side by side. Changing a weight here reorders them at once (the
   arithmetic is in CompareRank.ts, the same as the server's); nothing is
   saved until "Save weights". */
import { useMemo, useState } from "react";
import { Back, type PersonRef } from "@/components/bits";
import { rank, verdictLook, verdictText } from "@/components/CompareRank";
import { Facts, OptionMap, RateMark, WeightSelect } from "@/components/DecideBits";
import type { DecisionHead, FixedStay, Option, Priority, Rating, Weight } from "@/components/DecideTypes";
import { Form } from "@/lib/router";
import { T, t, route } from "../../../i18n";

export const wide = true;

interface Props {
  decision: DecisionHead; priorities: Priority[]; options: Option[]; before: FixedStay | null; after: FixedStay | null;
  weights: [string, string][]; me: PersonRef; has_nationality: boolean;
}

export default function Compare({ decision, priorities, options, before, after, weights, me, has_nationality }: Props) {
  const [weight, setWeight] = useState<Record<number, Weight>>(() => Object.fromEntries(priorities.map((p) => [p.id, p.weight])));
  const changed = priorities.some((p) => weight[p.id] !== p.weight);
  const live = useMemo(() => options.filter((o) => o.status !== "aside"), [options]);
  const ranking = useMemo(() => rank(
    priorities.map((p) => ({ ...p, weight: weight[p.id] })),
    Object.fromEntries(live.map((o) => [o.id, Object.fromEntries(Object.entries(o.ratings ?? {}).map(([k, r]) => [k, r.rating as Rating]))])),
  ), [priorities, weight, live]);
  const ordered = ranking.map((r) => ({ r, o: live.find((x) => x.id === r.option)! }));
  const shown = priorities.filter((p) => weight[p.id] !== "skip");
  return (
    <div className="decide compare">
      <Back href={decision.url}>{decision.title}</Back>
      <h1>{t("Compare")}</h1>
      <p className="lede">{t("In order of fit, best first. A must-have rated weak puts an option last whatever else it has going for it; “not known” never counts as good.")}</p>

      <Form action={`${decision.url}do/weights/`} keepScroll className="card compare-weights">
        <h2>{t("What matters")}</h2>
        <ul>
          {priorities.map((p) => (
            <li key={p.id}>
              <label htmlFor={`w${p.id}`}>{p.label}</label>
              <input type="hidden" name={`w_${p.id}`} value={weight[p.id]} />
              <WeightSelect value={weight[p.id]} weights={weights} label={t("How much “{label}” matters", { label: p.label })} onChange={(w) => setWeight({ ...weight, [p.id]: w })} />
            </li>
          ))}
        </ul>
        <p className="compare-save" aria-live="polite">
          {changed ? <><button type="submit" className="button small">{t("Save weights")}</button>
            <button type="button" className="link" onClick={() => setWeight(Object.fromEntries(priorities.map((p) => [p.id, p.weight])))}>{t("Put back")}</button>
            <span className="muted small">{t("Trying it out: the order below follows as you change them.")}</span></>
            : <span className="muted small">{t("Change a weight to see the order shift.")}</span>}
        </p>
      </Form>

      <div className="compare-cols" style={{ "--cols": ordered.length } as React.CSSProperties}>
        {ordered.map(({ r, o }, i) => {
          const look = verdictLook(r.verdict);
          return (
            <article key={o.id} className={`card compare-col${i === 0 && look.tone === "good" ? " lead" : ""}`} aria-label={`${o.title}: ${verdictText(r.verdict)}`}>
              <header>
                <span className={`verdict ${look.tone}`}><span aria-hidden="true">{look.mark}</span> {verdictText(r.verdict)}</span>
                <h2><a href={`${decision.url}?option=${o.id}`}>{o.title}</a></h2>
                <p className="muted small">{route(o.stops.map((s) => s.place.name)) || t("No stops yet")}</p>
              </header>
              <OptionMap option={o} before={before} after={after} colour={me.colour} ghosts={live} className="small" />
              {(r.breaks.length > 0 || r.catches.length > 0) && (
                <ul className="focus-catches">
                  {r.breaks.map((b) => <li key={b} className="bad"><T text="<span>✕</span> Must-have rated weak: <strong>{b}</strong>" span={<span aria-hidden="true" />} strong={<strong />} b={b} /></li>)}
                  {r.catches.map((c) => <li key={c}><span aria-hidden="true">!</span> {c}</li>)}
                </ul>
              )}
              <ul className="compare-fit">
                {shown.map((p) => {
                  const rating = o.ratings?.[String(p.id)];
                  return (
                    <li key={p.id} className={weight[p.id] === "must" ? "must" : ""}>
                      <span className="fit-label"><span>{p.label}</span>{weight[p.id] === "must" && <small className="muted">{t("Must have")}</small>}</span>
                      <RateMark rating={rating?.rating ?? "unknown"} />
                      {rating?.note && <small className="muted compare-note">{rating.note}</small>}
                    </li>
                  );
                })}
              </ul>
              {o.checks && <Facts checks={o.checks} decision={decision} hasNationality={has_nationality} compact />}
              <p><a className="button secondary small" href={`${decision.url}?option=${o.id}`}>{t("Look closer")}</a></p>
            </article>
          );
        })}
      </div>
      {live.length === 0 && <p className="empty"><T text="No options to compare yet. <a>Add one</a>." a={<a href={`${decision.url}options/new/`} />} /></p>}
    </div>
  );
}
