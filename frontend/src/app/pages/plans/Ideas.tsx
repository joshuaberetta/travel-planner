import { useMemo, useState } from "react";
import { Empty, PageHead, plural, type Source } from "@/components/bits";
import type { DecisionHead } from "@/components/DecideTypes";
import { Icon } from "@/components/Icon";
import { Form, visit } from "@/lib/router";

interface Tag { key: string; label: string }
interface MonthNote { month: number; month_name: string; rating: string; rating_label: string; crowds: string; prices: string; weather: string; highlight: string }
interface PlaceIdea {
  id: number; name: string; country_name: string; pitch: string; climate: string; tags: Tag[]; cost_label: string;
  year: string[]; months: MonthNote[]; sources: Source[]; checked: string | null;
  reasons: string[]; highlight: string; rating: string; been: boolean; taken: boolean;
}
interface Gap { start: string; end: string; nights: number; after: string; before: string }
interface Props {
  start: string; end: string; months: string[]; places: PlaceIdea[]; total: number;
  wishes: { tags: string[]; cheap: boolean; quiet: boolean }; new_only: boolean; from_you: boolean;
  tags: Tag[]; gaps: Gap[]; decision: DecisionHead | null; max_picks: number;
  urls: { self: string; details: string };
}

const LETTERS = "JFMAMJJASOND";
const RATING: Record<string, string> = { best: "Best time", good: "Good time", fair: "Fine, with drawbacks", avoid: "Better avoided" };
const day = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/** The twelve months as a strip, darker for better, with the asked months marked. */
function Year({ year, asked }: { year: string[]; asked: Set<number> }) {
  return (
    <ol className="idea-year" aria-label="The year, month by month">
      {year.map((r, i) => (
        <li key={i} className={`is-${r}${asked.has(i + 1) ? " asked" : ""}`} title={`${new Date(2001, i, 1).toLocaleDateString("en-GB", { month: "long" })}: ${RATING[r].toLowerCase()}`}>
          <span aria-hidden="true">{LETTERS[i]}</span>
          <span className="sr-only">{new Date(2001, i, 1).toLocaleDateString("en-GB", { month: "long" })}: {RATING[r]}</span>
        </li>
      ))}
    </ol>
  );
}

export default function Ideas(p: Props) {
  const [start, setStart] = useState(p.start);
  const [end, setEnd] = useState(p.end);
  const [tags, setTags] = useState(new Set(p.wishes.tags));
  const [cheap, setCheap] = useState(p.wishes.cheap);
  const [quiet, setQuiet] = useState(p.wishes.quiet);
  const [fresh, setFresh] = useState(p.new_only);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const asked = useMemo(() => new Set(p.places[0]?.months.map((m) => m.month) ?? []), [p.places]);
  const room = p.max_picks;

  function show(s = start, e = end) {
    const q = new URLSearchParams({ asked: "1", cheap: cheap ? "1" : "0", quiet: quiet ? "1" : "0" });
    if (p.decision) q.set("decision", p.decision.code); else { q.set("start", s); q.set("end", e); }
    if (fresh) q.set("new", "1");
    tags.forEach((t) => q.append("tag", t));
    visit(`${p.urls.self}?${q}`, { keepScroll: true });
  }
  const flip = (key: string) => setTags((old) => { const next = new Set(old); if (next.has(key)) next.delete(key); else next.add(key); return next; });
  const pick = (id: number) => setPicked((old) => { const next = new Set(old); if (next.has(id)) next.delete(id); else if (next.size < room) next.add(id); return next; });

  return (
    <div className="ideas">
      <PageHead title="Where next" />
      <p className="lede">
        {p.decision
          ? <>Places that suit <a href={p.decision.url}>{p.decision.title}</a> ({p.decision.dates}). Add the ones worth weighing.</>
          : <>Give a stretch of dates and Vagemo suggests places that are at their best then: the weather, the crowds, the prices and what's on. Send the ones you like to <a href="/decide/">Decide</a> and compare them side by side.</>}
      </p>

      <section className="card idea-ask">
        {!p.decision && (
          <>
            <div className="idea-dates">
              <label>From <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
              <label>To <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
            </div>
            {p.gaps.length > 0 && (
              <div className="idea-gaps">
                <span className="muted small">Open stretches in your plans</span>
                <div className="chips">
                  {p.gaps.map((g) => (
                    <button key={g.start} type="button" className={`chip${g.start === p.start && g.end === p.end ? " on" : ""}`} onClick={() => { setStart(g.start); setEnd(g.end); show(g.start, g.end); }}>
                      {day(g.start)} to {day(g.end)} <span className="muted">· {plural(g.nights, "night")}{g.after ? `, after ${g.after}` : ""}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
        <div>
          <span className="muted small">What you're after{p.from_you && <> · from <a href={p.urls.details}>your travel details</a> and priorities</>}</span>
          <div className="chips idea-tags">
            {p.tags.map((t) => <button key={t.key} type="button" className={`chip${tags.has(t.key) ? " on" : ""}`} aria-pressed={tags.has(t.key)} onClick={() => flip(t.key)}>{t.label}</button>)}
          </div>
        </div>
        <div className="idea-flags">
          <label><input type="checkbox" checked={quiet} onChange={(e) => setQuiet(e.target.checked)} /> Away from the crowds</label>
          <label><input type="checkbox" checked={cheap} onChange={(e) => setCheap(e.target.checked)} /> Easy on the budget</label>
          <label><input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} /> Only countries I haven't been to</label>
          <button type="button" className="button" onClick={() => show()}>Suggest places</button>
        </div>
      </section>

      {p.places.length === 0 ? (
        <Empty>
          <p><strong>Nothing fits {p.months.join(" and ")} with those wishes.</strong></p>
          <p className="muted">Try fewer of them, or different dates.</p>
        </Empty>
      ) : (
        <Form action={`${p.urls.self}${location.search}`} className="idea-form">
          {p.decision ? <input type="hidden" name="decision" value={p.decision.code} /> : <><input type="hidden" name="start" value={p.start} /><input type="hidden" name="end" value={p.end} /></>}
          <div className="idea-head">
            <h2>{p.months.join(" and ")}: {plural(p.places.length, "place")}{p.total > p.places.length && <span className="muted"> of {p.total} that fit</span>}</h2>
            <ul className="idea-legend" aria-label="What the shades mean">
              {["best", "good", "fair", "avoid"].map((r) => <li key={r}><i className={`is-${r}`} />{RATING[r]}</li>)}
            </ul>
          </div>
          <ul className="idea-list">
            {p.places.map((d) => {
              const on = picked.has(d.id);
              return (
                <li key={d.id} className={`card idea${on ? " picked" : ""}`}>
                  <div className="idea-top">
                    <div>
                      <h3>{d.name}</h3>
                      <span className="muted small">{d.country_name} · {d.cost_label}{d.been && " · you've been to this country"}</span>
                    </div>
                    <span className={`idea-badge is-${d.rating}`}>{RATING[d.rating]}</span>
                  </div>
                  <p>{d.pitch}</p>
                  <ul className="idea-why">
                    {d.reasons.map((r) => <li key={r}><Icon name="tick" /> {r[0].toUpperCase() + r.slice(1)}</li>)}
                    {d.highlight && <li><Icon name="star" /> {d.highlight}</li>}
                  </ul>
                  <Year year={d.year} asked={asked} />
                  {d.climate && <p className="muted small">{d.climate}</p>}
                  <p className="muted small idea-src">
                    {d.sources.length
                      ? <>Checked {d.checked}: {d.sources.slice(0, 3).map((s, i) => <span key={s.url}>{i > 0 && ", "}<a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a></span>)}</>
                      : "Starter notes, not yet checked against sources."}
                  </p>
                  {d.taken ? <p className="muted small"><Icon name="tick" /> Already an option</p> : (
                    <label className="idea-pick">
                      <input type="checkbox" name="place" value={d.id} checked={on} disabled={!on && picked.size >= room} onChange={() => pick(d.id)} />
                      {p.decision ? "Add as an option" : "Weigh this one"}
                    </label>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="idea-go">
            <span className="muted small">{picked.size ? `${picked.size} chosen` : `Choose up to ${room}`}. Nothing is planned or booked: they become options to compare.</span>
            <button type="submit" className="button" disabled={!picked.size}>{p.decision ? "Add to the decision" : "Compare these"}</button>
          </div>
        </Form>
      )}
      <p className="muted small">Seasons shift and festivals move, so check dates before you book. Notes come from Vagemo's season bank: about places, never about anyone's plans.</p>
    </div>
  );
}
