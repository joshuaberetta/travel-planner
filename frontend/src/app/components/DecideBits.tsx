/* Pieces shared by the pages for undecided plans. */
import { type ReactNode, useState } from "react";
import { Form, PostButton, visit } from "../lib/router";
import { here } from "./bits";
import {
  type Checks, type DecisionHead, type FixedStay, type Option, type Priority, type Rating, type Weight,
  RATING_WORDS, money,
} from "./DecideTypes";
import { Icon } from "./Icon";
import { type Arc, type Pin, WorldMap } from "./WorldMap";
import { number, T, t, tn, route as inOrder } from "../../i18n";

export function RateMark({ rating, by }: { rating: Rating; by?: string }) {
  return (
    <span className={`rate ${rating}`}>
      <i aria-hidden="true" />{t(RATING_WORDS[rating])}
      {by && by !== "you" && <small className="muted">{" "}<T text="by {by}" by={by} /></small>}
    </span>
  );
}

/** An option's route as pins and arcs: its stops in order, joined to the fixed stays either side. */
export function route(option: Option, before: FixedStay | null, after: FixedStay | null, colour: string, ghosts: Option[] = []) {
  const pins: Pin[] = [];
  const seen = new Set<string>();
  const add = (key: string, place: { name: string; city: string; lat: number; lng: number }, className: string, title: string) => {
    const at = `${place.lat},${place.lng}`;
    if (seen.has(at)) return;
    seen.add(at);
    pins.push({ key, lat: place.lat, lng: place.lng, label: place.city || place.name, title, className, ring: className.includes("fixed") ? colour : null });
  };
  option.stops.forEach((s, i) => add(`s${s.id}`, s.place, "status-tentative cat-option", `${i + 1}. ${s.place.name}, ${s.dates}`));
  if (before) add("before", before.place, "status-confirmed cat-fixed fixed", t("Before: {name}", { name: before.place.name }));
  if (after) add("after", after.place, "status-confirmed cat-fixed fixed", t("After: {name}", { name: after.place.name }));
  // Other options' stops, unseen: they only make every map in a comparison show the same part of the world.
  for (const g of ghosts) g.stops.forEach((s) => add(`g${s.id}`, s.place, "ghost", ""));
  const points = [before?.place, ...option.stops.map((s) => s.place), after?.place].filter((p): p is NonNullable<typeof p> => !!p);
  const arcs: Arc[] = [];
  for (let i = 0; i + 1 < points.length; i++) {
    const a = points[i], b = points[i + 1];
    if (a.lat === b.lat && a.lng === b.lng) continue;
    arcs.push({ key: `${i}`, from: [a.lng, a.lat], to: [b.lng, b.lat], colour, tentative: true });
  }
  // Look at the stops (in a comparison, every option's): the stays either side may be far off the edge.
  const look = ghosts.length ? pins.filter((p) => p.key.startsWith("s") || p.key.startsWith("g")).map((p) => p.key) : pins.filter((p) => p.key.startsWith("s")).map((p) => p.key);
  return { pins, arcs, look, countries: option.stops.map((s) => s.place.country) };
}

export function OptionMap({ option, before, after, colour, ghosts, className = "" }: {
  option: Option; before: FixedStay | null; after: FixedStay | null; colour: string; ghosts?: Option[]; className?: string;
}) {
  const { pins, arcs, look, countries } = route(option, before, after, colour, ghosts);
  if (!option.stops.length) return <p className="empty option-map">{t("No stops yet, so nothing to draw.")}</p>;
  return <WorldMap key={`${option.id}:${option.stops.map((s) => s.id).join()}`} pins={pins} arcs={arcs} countries={countries} look={look} fixed={!!ghosts} closest={ghosts ? 7 : undefined}
    className={`option-map ${className}`} label={t("Map of {title}: {stops}", { title: option.title, stops: inOrder(option.stops.map((s) => s.place.name)) })} />;
}

/** What would be true if this option were chosen, worked out by the same checks as real stays. */
export function Facts({ checks: c, decision, hasNationality, compact }: { checks: Checks; decision: DecisionHead; hasNationality: boolean; compact?: boolean }) {
  const rows: { key: string; label: string; value: ReactNode; flag?: "bad" | "warn" | "good" }[] = [];
  rows.push({
    key: "nights", label: t("Nights"), flag: c.runs_over ? "warn" : undefined,
    value: <>{c.nights}{c.wanted_nights !== c.nights && <span className="muted">{" "}<T text="of {wanted_nights}" wanted_nights={c.wanted_nights} /></span>}{c.runs_over && ` · ${t("runs past the end of the stretch")}`}</>,
  });
  rows.push({ key: "km", label: t("Travel"), value: c.km ? t("{km} km in all", { km: number(c.km) }) : t("No distance to count yet") });
  if (c.longest_hop) {
    rows.push({
      key: "hop", label: t("Longest leg"), flag: c.over_flight ? "bad" : undefined,
      value: <>{c.longest_hop.between}{c.longest_hop.hours !== null && `, ${t("about {hours} h in the air", { hours: c.longest_hop.hours })}`}
        {c.over_flight && <> · <T text="over your {max_flight_hours} h limit" max_flight_hours={number(decision.max_flight_hours ?? 0)} /></>}</>,
    });
  }
  if (c.cost !== null) {
    rows.push({
      key: "cost", label: t("Cost"), flag: c.over_budget ? "bad" : undefined,
      value: <>{money(c.cost, decision.currency)}{decision.budget && <span className="muted">{" "}<T text="of {budget}" budget={money(decision.budget, decision.currency)} /></span>}{c.over_budget && ` · ${t("over budget")}`}</>,
    });
  } else if (!compact) rows.push({ key: "cost", label: t("Cost"), value: <span className="muted">{t("No estimate yet")}</span> });
  if (c.schengen) {
    rows.push({
      key: "schengen", label: t("Schengen days"), flag: c.schengen.over ? "bad" : c.schengen.close ? "warn" : undefined,
      value: <><T text="{days} of {limit} in any 180" days={c.schengen.days} limit={c.schengen.limit} />{c.schengen.over ? ` · ${t("over the limit")}` : c.schengen.close ? ` · ${t("close to the limit")}` : ""}</>,
    });
  } else if (!hasNationality && !compact) {
    rows.push({ key: "schengen", label: t("Schengen days"), value: <span className="muted"><T text="Not checked: add your nationality in <a>travel details</a>" a={<a href="/todo/details/" />} /></span> });
  }
  rows.push({
    key: "people", label: t("People"), flag: c.people.length ? "good" : undefined,
    value: c.people.length ? (
      <ul className="facts-people">
        {c.people.map((p, i) => (
          <li key={i}><span className="dot" style={{ background: p.colour }} /> <strong>{p.name}</strong>{" "}
            {p.kind === "lives"
              ? p.where === "here" ? t("lives in {place}", { place: p.place }) : p.where === "nearby" ? t("lives {km} km away in {place}", { km: p.km, place: p.place }) : t("lives in the same country ({place})", { place: p.place })
              : p.where === "here" ? t("is in {place}", { place: p.place }) : p.where === "nearby" ? t("is {km} km away in {place}", { km: p.km, place: p.place }) : t("is in the same country ({place})", { place: p.place })}
            {p.kind === "plans" && <span className="muted"> · {p.dates}</span>}</li>
        ))}
      </ul>
    ) : <span className="muted">{t("Nobody you follow is near")}</span>,
  });
  if (c.clashes.length) {
    rows.push({
      key: "clash", label: t("Clashes"), flag: "bad",
      value: <ul className="facts-people">{c.clashes.map((x, i) => <li key={i}><T text="{place} overlaps {with} ({dates})" place={x.place} with={x.with} dates={x.dates} /></li>)}</ul>,
    });
  } else if (!compact) rows.push({ key: "clash", label: t("Clashes"), value: <span className="muted">{t("None with your fixed stays")}</span> });
  return (
    <dl className={`iffacts${compact ? " compact" : ""}`}>
      {rows.map((r) => (
        <div key={r.key} className={r.flag ?? ""}>
          <dt>{r.label}</dt>
          <dd>{r.flag === "bad" && <span className="flag" aria-hidden="true">✕ </span>}{r.flag === "warn" && <span className="flag" aria-hidden="true">! </span>}{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function WeightSelect({ value, weights, name, onChange, label }: {
  value: Weight; weights: [string, string][]; name?: string; onChange?: (w: Weight) => void; label: string;
}) {
  return (
    <select className={`weight w-${value}`} name={name} value={onChange ? value : undefined} defaultValue={onChange ? undefined : value} aria-label={label}
      onChange={(ev) => onChange?.(ev.target.value as Weight)}>
      {weights.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
    </select>
  );
}

/** What matters: a list of priorities with weights, and a way to add more.
    With `decision`, it is that decision's own copy; without, the standing list. */
export function Priorities({ priorities, suggested, weights, decision, heading = t("What matters to you"), children }: {
  priorities: Priority[]; suggested: string[]; weights: [string, string][]; decision?: string; heading?: string; children?: ReactNode;
}) {
  const [adding, setAdding] = useState(priorities.length === 0);
  const next = here();
  return (
    <section className="card matters" aria-labelledby="matters-h">
      <h2 id="matters-h">{heading}</h2>
      {children}
      {priorities.length > 0 && (
        <ul className="matters-list">
          {priorities.map((p) => (
            <li key={p.id}>
              <span className="matters-label"><strong>{p.label}</strong>{p.note && <small className="muted">{p.note}</small>}</span>
              <WeightSelect value={p.weight} weights={weights} label={t("How much “{label}” matters", { label: p.label })}
                onChange={(weight) => void visit(`/priorities/${p.id}/set/`, { method: "post", data: { weight, next }, keepScroll: true })} />
              <PostButton to={`/priorities/${p.id}/remove/`} data={{ next }} className="icon-button" aria-label={t("Remove “{label}”", { label: p.label })} title={t("Remove")}
                danger act={t("Remove")} confirm={decision ? t("Remove “{label}” and its ratings from this decision?", { label: p.label }) : undefined}><Icon name="close" /></PostButton>
            </li>
          ))}
        </ul>
      )}
      {adding ? (
        <Form action="/priorities/add/" keepScroll clear className="matters-add form">
          <input type="hidden" name="next" value={next} />
          {decision && <input type="hidden" name="decision" value={decision} />}
          {suggested.length > 0 && (
            <fieldset className="suggest">
              <legend>{t("Pick any that fit")}</legend>
              {suggested.map((s) => <label key={s} className="suggest-chip"><input type="checkbox" name="label" value={s} /><span>{s}</span></label>)}
            </fieldset>
          )}
          <div className="matters-own">
            <label className="field"><span>{t("Or in your own words")}</span><input type="text" name="label" maxLength={120} placeholder={t("Near the sea")} /></label>
            <label className="field"><span>{t("How much")}</span>
              <select name="weight" defaultValue="important">{weights.map(([v, text]) => <option key={v} value={v}>{text}</option>)}</select></label>
          </div>
          <div className="form-actions">
            <button type="submit" className="button small">{t("Add")}</button>
            {priorities.length > 0 && <button type="button" className="link" onClick={() => setAdding(false)}>{t("Cancel")}</button>}
          </div>
        </Form>
      ) : (
        <p className="matters-more"><button type="button" className="button secondary small" onClick={() => setAdding(true)}><Icon name="plus" />{" "}{t("Add something")}</button>
          <span className="muted small">{" "}{tn("{n} thing so far. “Must have” outranks everything else.", "{n} things so far. “Must have” outranks everything else.", priorities.length)}</span></p>
      )}
    </section>
  );
}
