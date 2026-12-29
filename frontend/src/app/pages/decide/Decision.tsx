/* One undecided stretch: its options side by side, the one in focus in
   detail, and everything recounted as if that one were chosen. */
import { useEffect, useState } from "react";
import { Back, Prose, Sources, type PersonRef } from "@/components/bits";
import { verdictLook, verdictText } from "@/components/CompareRank";
import { Facts, OptionMap, Priorities, RateMark } from "@/components/DecideBits";
import { DecideSwitch } from "@/components/DecideSwitch";
import { type DecisionHead, type FixedStay, type Option, type Priority, type Ranked, type Version, WEIGHT_WORDS, money } from "@/components/DecideTypes";
import { Icon } from "@/components/Icon";
import { LogoMark } from "@/components/LogoMark";
import { Form, PostButton, reload } from "@/lib/router";
import { number, t, T, tn, route } from "../../../i18n";

interface Props {
  decision: DecisionHead; priorities: Priority[]; suggested: string[]; options: Option[]; ranking: Ranked[];
  before: FixedStay | null; after: FixedStay | null; stays: FixedStay[]; history: Version[]; versions: number;
  weights: [string, string][]; ratings: [string, string][]; me: PersonRef; has_nationality: boolean;
  research: Research; together: { url: string; people: number; waiting: number };
}
interface Research {
  available: boolean; working: boolean; blocked: string; priorities: { id: number; label: string; note: string }[];
  most: number; options: number; last: string; summary: string; failed: string;
}

export default function DecisionPage(props: Props) {
  const { decision, priorities, options, ranking, before, after, stays, history, versions, me } = props;
  const live = options.filter((o) => o.status !== "aside");
  const aside = options.filter((o) => o.status === "aside");
  const chosen = options.find((o) => o.status === "chosen");
  const asked = Number(new URLSearchParams(location.search).get("option"));
  const [focusId, setFocus] = useState(() => (options.find((o) => o.id === asked) ?? chosen ?? live.find((o) => o.id === ranking[0]?.option) ?? live[0] ?? aside[0])?.id ?? 0);
  const focus = options.find((o) => o.id === focusId) ?? live[0] ?? aside[0] ?? null;
  useEffect(() => {
    if (!focus) return;
    const url = new URL(location.href);
    if (url.searchParams.get("option") === String(focus.id)) return;
    url.searchParams.set("option", String(focus.id));
    history_.replaceState(history_.state, "", url);
  }, [focus]);
  const open = decision.status === "open";
  const verdict = (o: Option) => ranking.find((r) => r.option === o.id);

  return (
    <div className="decide">
      <Back href="/decide/">{t("Decide")}</Back>
      <header className="decide-head">
        <div>
          <p className="dswitch-kicker">{decision.status_label} · {decision.dates}{decision.nights ? ` · ${tn("{n} night", "{n} nights", decision.nights)}` : ""}</p>
          <h1>{decision.title}</h1>
        </div>
        <div className="actions">
          {live.length > 1 && <a className="button" href={`${decision.url}compare/`}><Icon name="split" />{" "}{t("Compare")}</a>}
          <a className="button secondary" href={`/lines/${focus ? `?option=${focus.id}` : ""}`}><Icon name="lines" />{" "}{t("On the lines")}</a>
          {focus && focus.stops.length > 0 && open && <a className="button secondary" href={`/map/?decide=${decision.code}&option=${focus.id}`}><Icon name="globe" />{" "}{t("On the map")}</a>}
          <a className="button secondary" href={props.together.url}><Icon name="people" />{" "}{props.together.people ? tn("Comparing with {n}", "Comparing with {n}", props.together.people) : t("Compare together")}{props.together.waiting > 0 && <> <span className="tag">{props.together.waiting}</span></>}</a>
          <a className="button secondary" href={`${decision.url}edit/`}><Icon name="edit" />{" "}{t("Edit")}</a>
        </div>
      </header>
      {!!(decision.budget || decision.max_flight_hours) && (
        <p className="decide-limits">
          {decision.budget && <span className="tag"><T text="Budget {budget}" budget={money(decision.budget, decision.currency)} /></span>}
          {decision.max_flight_hours && <span className="tag"><T text="Flights up to {max_flight_hours} h" max_flight_hours={number(decision.max_flight_hours)} /></span>}
          {before && <span className="tag"><T text="After {name}" name={before.place.name} /></span>}
          {after && <span className="tag"><T text="Before {name}" name={after.place.name} /></span>}
        </p>
      )}
      {decision.notes && <Prose text={decision.notes} className="muted decide-notes" />}

      {decision.status === "decided" && chosen && (
        <section className="card decided">
          <h2><T text="<span>✓</span> You chose {title}" span={<span aria-hidden="true" />} title={chosen.title} /></h2>
          {chosen.reason && <p>{chosen.reason}</p>}
          {stays.length > 0 ? (
            <>
              <p className="muted">{tn("It became {n} stay: tentative and private until you change it.", "It became {n} stays: tentative and private until you change them.", stays.length)}</p>
              <ul className="plain">{stays.map((s) => <li key={s.id}><a href={s.url}>{s.place.name}</a><span className="muted">{s.dates}</span></li>)}</ul>
            </>
          ) : <p className="muted">{t("Its stays have since been removed.")}</p>}
          <PostButton to={`${decision.url}do/reopen/`} className="button secondary small"
            confirm={t("Open this again? Stays it made that you haven't changed are removed; any you have changed are kept.")}>{t("Change my mind")}</PostButton>
        </section>
      )}
      {decision.status === "dropped" && (
        <section className="card"><p>{t("Dropped. Nothing was chosen.")}</p><PostButton to={`${decision.url}do/pick-up/`} className="button secondary small">{t("Pick up again")}</PostButton></section>
      )}

      {live.length === 0 && aside.length === 0 ? (
        <section className="card empty">
          <p><T text="<strong>No options yet.</strong> Add the places you are weighing: “Italy”, “Spain by train”, “Stay put”." strong={<strong />} /></p>
          <p className="row-actions">
            <a className="button" href={`${decision.url}options/new/`}><Icon name="plus" />{" "}{t("Add an option")}</a>
            <a className="button secondary" href={`/ideas/?decision=${decision.code}`}><Icon name="star" />{" "}{t("Suggest places for these dates")}</a>
          </p>
        </section>
      ) : (
        <>
          {open && live.length > 0 && (
            <DecideSwitch decision={decision} options={live} value={focus?.id ?? 0} onChange={setFocus} ranking={ranking} bare>
              <p className="dswitch-foot">
                <a className="button secondary small" href={`${decision.url}options/new/`}><Icon name="plus" />{" "}{t("Add an option")}</a>
                <a className="button secondary small" href={`/ideas/?decision=${decision.code}`}><Icon name="star" />{" "}{t("Suggest places")}</a>
                <span className="muted">{t("Switch between them: everything below is counted as if that one were chosen.")}</span>
              </p>
            </DecideSwitch>
          )}
          {focus && <Focus key={focus.id} option={focus} verdict={verdict(focus)} {...props} colour={me.colour} />}
        </>
      )}

      {aside.length > 0 && (
        <section className="card" aria-labelledby="aside-h">
          <h2 id="aside-h">{t("Set aside")}</h2>
          <ul className="plain aside-list">
            {aside.map((o) => (
              <li key={o.id}>
                <span><button type="button" className="link" onClick={() => setFocus(o.id)}>{o.title}</button>
                  <span className="muted"> {route(o.stops.map((s) => s.place.name))}{o.reason && ` · ${o.reason}`}</span></span>
                {open && <PostButton to={`${decision.url}options/${o.id}/back/`} className="button secondary small">{t("Bring back")}</PostButton>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <Priorities priorities={priorities} suggested={props.suggested} weights={props.weights} decision={decision.code} heading={t("What matters for this one")}>
        <p className="muted small"><T text="This decision's own copy of <a>your list</a>: change it here without changing the list." a={<a href="/todo/details/#matters" />} /></p>
      </Priorities>

      {open && props.research.available && <ResearchCard research={props.research} action={`${decision.url}research/`} />}

      <section className="card" aria-labelledby="history-h">
        <h2 id="history-h">{t("History")}</h2>
        <p className="muted small">{t("Every change is kept, so you can look back or go back.")}</p>
        <ol className="history">
          {history.map((v, i) => (
            <li key={v.number}>
              <span className="history-what">{v.summary}</span>
              <span className="muted small">{v.when}{v.by !== "you" && ` · ${t("by {by}", { by: v.by })}`}</span>
              {i === 0 ? <span className="tag">{t("Now")}</span> : <a href={v.url}>{t("See this version")}</a>}
            </li>
          ))}
        </ol>
        {versions > history.length && <p><a href={`${decision.url}history/`}><T text="All {versions} versions" versions={versions} /></a></p>}
      </section>
      <p className="decide-danger">
        {open && <PostButton to={`${decision.url}do/drop/`} className="link" danger confirm={t("Drop this decision without choosing? It is kept, and you can pick it up again.")}>{t("Drop without choosing")}</PostButton>}
        <a className="link danger" href={`${decision.url}delete/`}>{t("Delete")}</a>
      </p>
    </div>
  );
}

const history_ = window.history;

function Focus({ option, verdict, decision, priorities, before, after, ratings, has_nationality, research, colour }: Props & { option: Option; verdict?: Ranked; colour: string }) {
  const base = `${decision.url}options/${option.id}/`;
  const open = decision.status === "open" && option.status === "open";
  const [rating, setRating] = useState<number | null>(null);
  const [choosing, setChoosing] = useState(false);
  useEffect(() => setRating(null), [option.ratings]);  // saved: fold the form away
  const look = verdict ? verdictLook(verdict.verdict) : null;
  const counted = priorities.filter((p) => p.weight !== "skip");
  return (
    <section className="focus" aria-label={t("{title}, in detail", { title: option.title })}>
      <div className="card focus-main">
        <header className="focus-head">
          <div>
            <h2>{option.title}</h2>
            {option.based_on && <p className="muted small"><T text="A variant of {title}" title={option.based_on.title} /></p>}
            {option.status === "aside" && <p className="muted small">{t("Set aside")}{option.reason && `: ${option.reason}`}</p>}
          </div>
          {look && verdict && <span className={`verdict big ${look.tone}`}><span aria-hidden="true">{look.mark}</span> {verdictText(verdict.verdict)}</span>}
        </header>
        {verdict && (verdict.breaks.length > 0 || verdict.catches.length > 0) && (
          <ul className="focus-catches">
            {verdict.breaks.map((b) => <li key={b} className="bad"><T text="<span>✕</span> Must-have rated weak: <strong>{b}</strong>" span={<span aria-hidden="true" />} strong={<strong />} b={b} /></li>)}
            {verdict.catches.map((c) => <li key={c}><span aria-hidden="true">!</span> {c}</li>)}
          </ul>
        )}
        {option.notes && <Prose text={option.notes} />}
        <div className="focus-route">
          <OptionMap option={option} before={before} after={after} colour={colour} />
          <ol className="route-list">
            {before && <li className="fixed"><span className="route-dot" style={{ borderColor: colour, background: colour }} /><span><a href={before.url}>{before.place.name}</a><small className="muted"><T text="until {date}" date={before.dates.replace(/^.*– /, "")} /></small></span></li>}
            {option.stops.map((s) => (
              <li key={s.id}><span className="route-dot" style={{ borderColor: colour }} />
                <span><strong>{s.place.name}</strong><small className="muted">{s.dates} · {tn("{n} night", "{n} nights", s.nights)}{s.pinned && ` · ${t("fixed")}`}</small></span></li>
            ))}
            {after && <li className="fixed"><span className="route-dot" style={{ borderColor: colour, background: colour }} /><span><a href={after.url}>{after.place.name}</a><small className="muted"><T text="from {date}" date={after.dates.replace(/ – .*$/, "")} /></small></span></li>}
          </ol>
        </div>
        {option.orders && option.orders.filter((o) => !o.current).length > 0 && open && (
          <div className="orders">
            <h3>{t("A better order?")}</h3>
            <ul className="plain">
              {option.orders.filter((o) => !o.current).map((o) => (
                <li key={o.ids.join()}>
                  <span><strong>{route(o.names)}</strong><small className="muted"> {o.reason}</small></span>
                  <PostButton to={`${base}order/`} data={{ ids: o.ids.join(",") }} className="button secondary small">{t("Use this order")}</PostButton>
                </li>
              ))}
            </ul>
          </div>
        )}
        {open && (
          <div className="focus-actions">
            {choosing ? (
              <Form action={`${base}choose/`} className="choose form">
                <p><T one="<strong>Choose {title}?</strong> Its {n} stop becomes a tentative stay, private until you share it. The other options are set aside, not deleted, and you can change your mind." n={option.stops.length} text="<strong>Choose {title}?</strong> Its {n} stops become tentative stays, private until you share them. The other options are set aside, not deleted, and you can change your mind." strong={<strong />} title={option.title} /></p>
                <label className="field"><span><T text="Why this one <small>(optional)</small>" small={<small className="muted" />} /></span><input type="text" name="reason" maxLength={300} /></label>
                <div className="form-actions"><button type="submit" className="button"><T text="Choose {title}" title={option.title} /></button><button type="button" className="link" onClick={() => setChoosing(false)}>{t("Not yet")}</button></div>
              </Form>
            ) : (
              <>
                <button type="button" className="button" disabled={!option.stops.length} onClick={() => setChoosing(true)}><Icon name="tick" />{" "}{t("Choose this")}</button>
                <a className="button secondary" href={option.edit}><Icon name="edit" />{" "}{t("Edit stops")}</a>
                <PostButton to={`${base}copy/`} className="button secondary" keepScroll={false}>{t("Copy this option")}</PostButton>
                <PostButton to={`${base}aside/`} className="button secondary">{t("Set aside##button")}</PostButton>
              </>
            )}
          </div>
        )}
        {decision.status === "open" && option.status === "aside" && (
          <div className="focus-actions"><PostButton to={`${base}back/`} className="button secondary">{t("Bring back")}</PostButton></div>
        )}
      </div>

      {option.checks && (
          <section className="card focus-if" aria-labelledby="if-h">
            <h3 id="if-h">{t("If you choose this")}</h3>
            <Facts checks={option.checks} decision={decision} hasNationality={has_nationality} />
          </section>
      )}
        <section className="card focus-fit" aria-labelledby="fit-h">
          <h3 id="fit-h">{t("How it fits what matters")}</h3>
          {counted.length === 0 ? <p className="muted">{t("Add what matters to you below, then rate each option against it.")}</p> : (
            <ul className="fit">
              {counted.map((p) => {
                const r = option.ratings?.[String(p.id)];
                return (
                  <li key={p.id}>
                    <div className="fit-row">
                      <span className="fit-label"><strong>{p.label}</strong><small className="muted">{t(WEIGHT_WORDS[p.weight])}</small></span>
                      <RateMark rating={r?.rating ?? "unknown"} by={r?.by} />
                      {decision.status === "open" && <button type="button" className="link small" aria-expanded={rating === p.id} onClick={() => setRating(rating === p.id ? null : p.id)}>{r ? t("Change") : t("Rate")}<span className="sr"> {p.label}</span></button>}
                    </div>
                    {r?.note && rating !== p.id && <p className="fit-note">{r.note}</p>}
                    {r && r.sources.length > 0 && rating !== p.id && <Sources list={r.sources} />}
                    {rating === p.id && (
                      <Form action={`${base}rate/`} keepScroll className="fit-form form">
                        <input type="hidden" name="priority" value={p.id} />
                        <div className="segmented" role="radiogroup" aria-label={`${option.title}: ${p.label}`}>
                          {ratings.map(([v, text]) => (
                            <label key={v}><input type="radio" name="rating" value={v} defaultChecked={(r?.rating ?? "unknown") === v} /><span>{text}</span></label>
                          ))}
                        </div>
                        <label className="field"><span className="sr">{t("Why")}</span><input type="text" name="note" maxLength={500} defaultValue={r?.note ?? ""} placeholder={t("Why (optional)")} /></label>
                        <div className="form-actions"><button type="submit" className="button small">{t("Save")}</button></div>
                      </Form>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          <p className="muted small">{decision.status === "open" && research.available ? <T text="Your own judgement, or let <a>the research on this page</a> rate them, with sources. Your own AI assistant can do it too, through the connector. A rating you set is never overwritten." a={<a href="#research" />} /> : t("Your own judgement, or ask your AI assistant to research and rate them through the connector. A rating you set is never overwritten.")}</p>
        </section>
    </section>
  );
}

/** Ask the built-in research to rate the open options on what matters.
    Nothing is sent until the button is pressed, and only what is ticked. */
function ResearchCard({ research, action }: { research: Research; action: string }) {
  useEffect(() => {
    if (!research.working) return;
    const timer = setInterval(() => { void reload(); }, 4000);
    return () => clearInterval(timer);
  }, [research.working]);
  return (
    <section className="card decide-research" id="research" aria-labelledby="research-h">
      <h2 id="research-h">{t("Research the options")}</h2>
      {research.working ? (
        <p className="under-way" role="status"><LogoMark working size={22} /><span>{t("Researching… the ratings appear above when it is done. You can leave and come back.")}</span></p>
      ) : (
        <>
          <p className="muted small">{t("Vagemo looks up how each open option does on what you tick, for these dates, and saves a rating with its sources. Ratings you set yourself are never changed, and the ranking stays plain arithmetic.")}</p>
          {research.last && <p className="small"><b>{research.last}</b> {research.summary}</p>}
          {research.failed && <p className="error small">{research.failed}</p>}
          {research.blocked ? <p className="muted">{research.blocked}</p> : (
            <Form action={action}>
              <fieldset className="research-pick">
                <legend className="small">{t("Research these (up to {n})", { n: research.most })}</legend>
                {research.priorities.map((p, i) => (
                  <label key={p.id}>
                    <input type="checkbox" name="p" value={p.id} defaultChecked={i < research.most} /> {p.label}
                    {p.note && <span className="muted small"> {p.note}</span>}
                  </label>
                ))}
              </fieldset>
              <p className="muted small">{t("Sent to the AI: each option's places and dates, where you are coming from and going next, and the things you tick here with their notes. Nothing else about you. It uses some of this month's AI allowance.")}</p>
              <button type="submit" className="button">{tn("Research {n} option", "Research {n} options", research.options)}</button>
            </Form>
          )}
        </>
      )}
    </section>
  );
}
