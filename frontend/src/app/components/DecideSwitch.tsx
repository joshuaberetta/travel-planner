/* The option switcher: one undecided stretch, and which of its options is in
   focus. Used above the travel lines, over the map and on the decision page. */
import type { ReactNode } from "react";
import { verdictLook, verdictText } from "./CompareRank";
import { type DecisionHead, type Option, type Ranked, shortSpan } from "./DecideTypes";
import { T, t, route } from "../../i18n";

interface Props {
  decision: DecisionHead;
  options: Option[];
  value: number;
  onChange: (id: number) => void;
  ranking?: Ranked[];
  /** Over the map: glass, and no link out. */
  glass?: boolean;
  /** On the decision's own page, which already has its title. */
  bare?: boolean;
  children?: ReactNode;
}

export function DecideSwitch({ decision, options, value, onChange, ranking, glass, bare, children }: Props) {
  const move = (ev: React.KeyboardEvent, i: number) => {
    const to = ev.key === "ArrowRight" ? i + 1 : ev.key === "ArrowLeft" ? i - 1 : ev.key === "Home" ? 0 : ev.key === "End" ? options.length - 1 : null;
    if (to === null) return;
    ev.preventDefault();
    const next = options[(to + options.length) % options.length];
    onChange(next.id);
    (ev.currentTarget.parentElement?.children[(to + options.length) % options.length] as HTMLElement | undefined)?.focus();
  };
  return (
    <section className={`dswitch${glass ? " glass" : ""}`} aria-label={t("Undecided: {title}", { title: decision.title })}>
      {!bare && <p className="dswitch-head">
        <span className="dswitch-kicker"><T text="Undecided · {start}" start={shortSpan(decision.start, decision.end)} /></span>
        {glass ? <strong>{decision.title}</strong> : <a href={decision.url}><strong>{decision.title}</strong></a>}
      </p>}
      <div className="dswitch-tabs" role="tablist" aria-label={t("Option in focus")}>
        {options.map((o, i) => {
          const verdict = ranking?.find((r) => r.option === o.id)?.verdict;
          const look = verdict ? verdictLook(verdict) : null;
          const on = o.id === value;
          return (
            <button key={o.id} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1} className={`dswitch-tab${on ? " on" : ""}`}
              onClick={() => onChange(o.id)} onKeyDown={(ev) => move(ev, i)}>
              <span className="dswitch-title">{o.title}</span>
              <span className="dswitch-route">{route(o.stops.map((s) => s.place.city || s.place.name)) || t("No stops yet")}</span>
              {look && <span className={`verdict ${look.tone}`}><span aria-hidden="true">{look.mark}</span> {verdictText(verdict!)}</span>}
            </button>
          );
        })}
      </div>
      {children}
    </section>
  );
}
