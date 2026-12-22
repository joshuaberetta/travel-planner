/* One undecided stretch: its options side by side, the one in focus in
   detail, and everything recounted as if that one were chosen. */
import { useEffect, useState } from "react";
import { Back, Prose, Sources, type PersonRef, plural } from "@/components/bits";
import { verdictLook } from "@/components/CompareRank";
import { Facts, OptionMap, Priorities, RateMark } from "@/components/DecideBits";
import { DecideSwitch } from "@/components/DecideSwitch";
import { type DecisionHead, type FixedStay, type Option, type Priority, type Ranked, type Version, WEIGHT_WORDS, money } from "@/components/DecideTypes";
import { Icon } from "@/components/Icon";
import { Form, PostButton } from "@/lib/router";

interface Props {
  decision: DecisionHead; priorities: Priority[]; suggested: string[]; options: Option[]; ranking: Ranked[];
  before: FixedStay | null; after: FixedStay | null; stays: FixedStay[]; history: Version[]; versions: number;
  weights: [string, string][]; ratings: [string, string][]; me: PersonRef; has_nationality: boolean;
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
      <Back href="/decide/">Decide</Back>
      <header className="decide-head">
        <div>
          <p className="dswitch-kicker">{decision.status_label} · {decision.dates}{decision.nights ? ` · ${plural(decision.nights, "night")}` : ""}</p>
          <h1>{decision.title}</h1>
        </div>
        <div className="actions">
          {live.length > 1 && <a className="button" href={`${decision.url}compare/`}><Icon name="split" /> Compare</a>}
          <a className="button secondary" href={`/lines/${focus ? `?option=${focus.id}` : ""}`}><Icon name="lines" /> On the lines</a>
          {focus && focus.stops.length > 0 && open && <a className="button secondary" href={`/map/?decide=${decision.code}&option=${focus.id}`}><Icon name="globe" /> On the map</a>}
          <a className="button secondary" href={`${decision.url}edit/`}><Icon name="edit" /> Edit</a>
        </div>
      </header>
      {(decision.notes || decision.budget || decision.max_flight_hours) && (
        <p className="decide-limits">
          {decision.budget && <span className="tag">Budget {money(decision.budget, decision.currency)}</span>}
          {decision.max_flight_hours && <span className="tag">Flights up to {decision.max_flight_hours} h</span>}
          {before && <span className="tag">After {before.place.name}</span>}
          {after && <span className="tag">Before {after.place.name}</span>}
          {decision.notes && <span className="muted">{decision.notes}</span>}
        </p>
      )}

      {decision.status === "decided" && chosen && (
        <section className="card decided">
          <h2><span aria-hidden="true">✓</span> You chose {chosen.title}</h2>
          {chosen.reason && <p>{chosen.reason}</p>}
          {stays.length > 0 ? (
            <>
              <p className="muted">It became {plural(stays.length, "stay")}: tentative and private until you change them.</p>
              <ul className="plain">{stays.map((s) => <li key={s.id}><a href={s.url}>{s.place.name}</a><span className="muted">{s.dates}</span></li>)}</ul>
            </>
          ) : <p className="muted">Its stays have since been removed.</p>}
          <PostButton to={`${decision.url}do/reopen/`} className="button secondary small"
            confirm="Open this again? Stays it made that you haven't changed are removed; any you have changed are kept.">Change my mind</PostButton>
        </section>
      )}
      {decision.status === "dropped" && (
        <section className="card"><p>Dropped. Nothing was chosen.</p><PostButton to={`${decision.url}do/pick-up/`} className="button secondary small">Pick up again</PostButton></section>
      )}

      {live.length === 0 && aside.length === 0 ? (
        <section className="card empty">
          <p><strong>No options yet.</strong> Add the places you are weighing: “Italy”, “Spain by train”, “Stay put”.</p>
          <p className="row-actions">
            <a className="button" href={`${decision.url}options/new/`}><Icon name="plus" /> Add an option</a>
            <a className="button secondary" href={`/ideas/?decision=${decision.code}`}><Icon name="star" /> Suggest places for these dates</a>
          </p>
        </section>
      ) : (
        <>
          {open && live.length > 0 && (
            <DecideSwitch decision={decision} options={live} value={focus?.id ?? 0} onChange={setFocus} ranking={ranking} bare>
              <p className="dswitch-foot">
                <a className="button secondary small" href={`${decision.url}options/new/`}><Icon name="plus" /> Add an option</a>
                <a className="button secondary small" href={`/ideas/?decision=${decision.code}`}><Icon name="star" /> Suggest places</a>
                <span className="muted">Switch between them: everything below is counted as if that one were chosen.</span>
              </p>
            </DecideSwitch>
          )}
          {focus && <Focus key={focus.id} option={focus} verdict={verdict(focus)} {...props} colour={me.colour} />}
        </>
      )}

      {aside.length > 0 && (
        <section className="card" aria-labelledby="aside-h">
          <h2 id="aside-h">Set aside</h2>
          <ul className="plain aside-list">
            {aside.map((o) => (
              <li key={o.id}>
                <span><button type="button" className="link" onClick={() => setFocus(o.id)}>{o.title}</button>
                  <span className="muted"> {o.stops.map((s) => s.place.name).join(" → ")}{o.reason && ` · ${o.reason}`}</span></span>
                {open && <PostButton to={`${decision.url}options/${o.id}/back/`} className="button secondary small">Bring back</PostButton>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <Priorities priorities={priorities} suggested={props.suggested} weights={props.weights} decision={decision.code} heading="What matters for this one">
        <p className="muted small">This decision's own copy of <a href="/todo/details/#matters">your list</a>: change it here without changing the list.</p>
      </Priorities>

      <section className="card" aria-labelledby="history-h">
        <h2 id="history-h">History</h2>
        <p className="muted small">Every change is kept, so you can look back or go back.</p>
        <ol className="history">
          {history.map((v, i) => (
            <li key={v.number}>
              <span className="history-what">{v.summary}</span>
              <span className="muted small">{v.when}{v.by !== "you" && ` · by ${v.by}`}</span>
              {i === 0 ? <span className="tag">Now</span> : <a href={v.url}>See this version</a>}
            </li>
          ))}
        </ol>
        {versions > history.length && <p><a href={`${decision.url}history/`}>All {versions} versions</a></p>}
      </section>
      <p className="decide-danger">
        {open && <PostButton to={`${decision.url}do/drop/`} className="link" confirm="Drop this decision without choosing? It is kept, and you can pick it up again.">Drop without choosing</PostButton>}
        <a className="link danger" href={`${decision.url}delete/`}>Delete</a>
      </p>
    </div>
  );
}

const history_ = window.history;

function Focus({ option, verdict, decision, priorities, before, after, ratings, has_nationality, colour }: Props & { option: Option; verdict?: Ranked; colour: string }) {
  const base = `${decision.url}options/${option.id}/`;
  const open = decision.status === "open" && option.status === "open";
  const [rating, setRating] = useState<number | null>(null);
  const [choosing, setChoosing] = useState(false);
  useEffect(() => setRating(null), [option.ratings]);  // saved: fold the form away
  const look = verdict ? verdictLook(verdict.verdict) : null;
  const counted = priorities.filter((p) => p.weight !== "skip");
  return (
    <section className="focus" aria-label={`${option.title}, in detail`}>
      <div className="card focus-main">
        <header className="focus-head">
          <div>
            <h2>{option.title}</h2>
            {option.based_on && <p className="muted small">A variant of {option.based_on.title}</p>}
            {option.status === "aside" && <p className="muted small">Set aside{option.reason && `: ${option.reason}`}</p>}
          </div>
          {look && verdict && <span className={`verdict big ${look.tone}`}><span aria-hidden="true">{look.mark}</span> {verdict.verdict}</span>}
        </header>
        {verdict && (verdict.breaks.length > 0 || verdict.catches.length > 0) && (
          <ul className="focus-catches">
            {verdict.breaks.map((b) => <li key={b} className="bad"><span aria-hidden="true">✕</span> Must-have rated weak: <strong>{b}</strong></li>)}
            {verdict.catches.map((c) => <li key={c}><span aria-hidden="true">!</span> {c}</li>)}
          </ul>
        )}
        {option.notes && <Prose text={option.notes} links />}
        <div className="focus-route">
          <OptionMap option={option} before={before} after={after} colour={colour} />
          <ol className="route-list">
            {before && <li className="fixed"><span className="route-dot" style={{ borderColor: colour, background: colour }} /><span><a href={before.url}>{before.place.name}</a><small className="muted">until {before.dates.replace(/^.*– /, "")}</small></span></li>}
            {option.stops.map((s) => (
              <li key={s.id}><span className="route-dot" style={{ borderColor: colour }} />
                <span><strong>{s.place.name}</strong><small className="muted">{s.dates} · {plural(s.nights, "night")}{s.pinned && " · fixed"}</small></span></li>
            ))}
            {after && <li className="fixed"><span className="route-dot" style={{ borderColor: colour, background: colour }} /><span><a href={after.url}>{after.place.name}</a><small className="muted">from {after.dates.replace(/ – .*$/, "")}</small></span></li>}
          </ol>
        </div>
        {option.orders && option.orders.filter((o) => !o.current).length > 0 && open && (
          <div className="orders">
            <h3>A better order?</h3>
            <ul className="plain">
              {option.orders.filter((o) => !o.current).map((o) => (
                <li key={o.ids.join()}>
                  <span><strong>{o.names.join(" → ")}</strong><small className="muted"> {o.reason}</small></span>
                  <PostButton to={`${base}order/`} data={{ ids: o.ids.join(",") }} className="button secondary small">Use this order</PostButton>
                </li>
              ))}
            </ul>
          </div>
        )}
        {open && (
          <div className="focus-actions">
            {choosing ? (
              <Form action={`${base}choose/`} className="choose form">
                <p><strong>Choose {option.title}?</strong> Its {plural(option.stops.length, "stop")} become tentative stays, private until you share them. The other options are set aside, not deleted, and you can change your mind.</p>
                <label className="field"><span>Why this one <small className="muted">(optional)</small></span><input type="text" name="reason" maxLength={300} /></label>
                <div className="form-actions"><button type="submit" className="button">Choose {option.title}</button><button type="button" className="link" onClick={() => setChoosing(false)}>Not yet</button></div>
              </Form>
            ) : (
              <>
                <button type="button" className="button" disabled={!option.stops.length} onClick={() => setChoosing(true)}><Icon name="tick" /> Choose this</button>
                <a className="button secondary" href={option.edit}><Icon name="edit" /> Edit stops</a>
                <PostButton to={`${base}copy/`} className="button secondary" keepScroll={false}>Copy this option</PostButton>
                <PostButton to={`${base}aside/`} className="button secondary">Set aside</PostButton>
              </>
            )}
          </div>
        )}
        {decision.status === "open" && option.status === "aside" && (
          <div className="focus-actions"><PostButton to={`${base}back/`} className="button secondary">Bring back</PostButton></div>
        )}
      </div>

      {option.checks && (
          <section className="card focus-if" aria-labelledby="if-h">
            <h3 id="if-h">If you choose this</h3>
            <Facts checks={option.checks} decision={decision} hasNationality={has_nationality} />
          </section>
      )}
        <section className="card focus-fit" aria-labelledby="fit-h">
          <h3 id="fit-h">How it fits what matters</h3>
          {counted.length === 0 ? <p className="muted">Add what matters to you below, then rate each option against it.</p> : (
            <ul className="fit">
              {counted.map((p) => {
                const r = option.ratings?.[String(p.id)];
                return (
                  <li key={p.id}>
                    <div className="fit-row">
                      <span className="fit-label"><strong>{p.label}</strong><small className="muted">{WEIGHT_WORDS[p.weight]}</small></span>
                      <RateMark rating={r?.rating ?? "unknown"} by={r?.by} />
                      {decision.status === "open" && <button type="button" className="link small" aria-expanded={rating === p.id} onClick={() => setRating(rating === p.id ? null : p.id)}>{r ? "Change" : "Rate"}<span className="sr"> {p.label}</span></button>}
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
                        <label className="field"><span className="sr">Why</span><input type="text" name="note" maxLength={500} defaultValue={r?.note ?? ""} placeholder="Why (optional)" /></label>
                        <div className="form-actions"><button type="submit" className="button small">Save</button></div>
                      </Form>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          <p className="muted small">Your own judgement, or ask your AI assistant to research and rate them through the connector. A rating you set is never overwritten.</p>
        </section>
    </section>
  );
}
