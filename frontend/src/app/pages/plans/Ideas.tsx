import { useMemo, useState } from "react";
import { Empty, PageHead, type Source } from "@/components/bits";
import type { DecisionHead } from "@/components/DecideTypes";
import { Icon } from "@/components/Icon";
import { Form, visit } from "@/lib/router";
import { list, locale, monthName, msg, T, t, tn } from "../../../i18n";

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
const RATING: Record<string, string> = { best: msg("Best time"), good: msg("Good time"), fair: msg("Fine, with drawbacks"), avoid: msg("Better avoided") };
const day = (iso: string, year = false) => new Date(iso + "T12:00:00").toLocaleDateString(locale(), { day: "numeric", month: "short", ...(year ? { year: "numeric" } : {}) });

/** The twelve months as a strip, darker for better, with the asked months marked. */
function Year({ year, asked }: { year: string[]; asked: Set<number> }) {
  return (
    <ol className="idea-year" aria-label={t("The year, month by month")}>
      {year.map((r, i) => (
        <li key={i} className={`is-${r}${asked.has(i + 1) ? " asked" : ""}`} title={`${monthName(i, "long")}: ${t(RATING[r]).toLowerCase()}`}>
          <span aria-hidden="true">{LETTERS[i]}</span>
          <span className="sr-only">{monthName(i, "long")}: {t(RATING[r])}</span>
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
  // Said once above the cards when most are starter notes, and on a card only when it differs from the rest.
  const starters = p.places.filter((d) => !d.sources.length).length;
  const mostly = starters * 2 > p.places.length;

  function show(s = start, e = end) {
    const q = new URLSearchParams({ asked: "1", cheap: cheap ? "1" : "0", quiet: quiet ? "1" : "0" });
    if (p.decision) q.set("decision", p.decision.code); else { q.set("start", s); q.set("end", e); }
    if (fresh) q.set("new", "1");
    tags.forEach((tag) => q.append("tag", tag));
    visit(`${p.urls.self}?${q}`, { keepScroll: true });
  }
  const flip = (key: string) => setTags((old) => { const next = new Set(old); if (next.has(key)) next.delete(key); else next.add(key); return next; });
  const pick = (id: number) => setPicked((old) => { const next = new Set(old); if (next.has(id)) next.delete(id); else if (next.size < room) next.add(id); return next; });

  return (
    <div className="ideas">
      <PageHead title={t("Where next")} />
      <p className="lede">
        {p.decision
          ? <><T text="Places that suit <a>{title}</a> ({dates}). Add the ones worth weighing." a={<a href={p.decision.url} />} title={p.decision.title} dates={p.decision.dates} /></>
          : <><T text="Give a stretch of dates and Vagemo suggests places that are at their best then: the weather, the crowds, the prices and what's on. Send the ones you like to <a>Decide</a> and compare them side by side." a={<a href="/decide/" />} /></>}
      </p>

      <section className="card idea-ask">
        {!p.decision && (
          <>
            <div className="idea-dates">
              <label>{t("From")}{" "}<input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
              <label>{t("To")}{" "}<input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
            </div>
            {p.gaps.length > 0 && (
              <div className="idea-gaps">
                <span className="muted small">{t("Open stretches in your plans")}</span>
                <div className="chips">
                  {p.gaps.map((g) => (
                    <button key={g.start} type="button" className={`chip${g.start === p.start && g.end === p.end ? " on" : ""}`} onClick={() => { setStart(g.start); setEnd(g.end); show(g.start, g.end); }}>
                      <T text="{start} to {end}" start={day(g.start, g.start.slice(0, 4) !== g.end.slice(0, 4))} end={day(g.end, true)} />{" "}<span className="muted">· {tn("{n} night", "{n} nights", g.nights)}{g.after ? `, ${t("after {after}", { after: g.after })}` : ""}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
        <div>
          <span className="muted small">{t("What you're after")}{p.from_you && <> · <T text="from <a>your travel details</a> and priorities" a={<a href={p.urls.details} />} /></>}</span>
          <div className="chips idea-tags">
            {p.tags.map((tag) => <button key={tag.key} type="button" className={`chip${tags.has(tag.key) ? " on" : ""}`} aria-pressed={tags.has(tag.key)} onClick={() => flip(tag.key)}>{tag.label}</button>)}
          </div>
        </div>
        <div className="idea-flags">
          <label><input type="checkbox" checked={quiet} onChange={(e) => setQuiet(e.target.checked)} />{" "}{t("Away from the crowds")}</label>
          <label><input type="checkbox" checked={cheap} onChange={(e) => setCheap(e.target.checked)} />{" "}{t("Easy on the budget")}</label>
          <label><input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} />{" "}{t("Only countries I haven't been to")}</label>
          <button type="button" className="button" onClick={() => show()}>{t("Suggest places")}</button>
        </div>
      </section>

      {p.places.length === 0 ? (
        <Empty>
          <p><strong><T text="Nothing fits {months} with those wishes." months={list(p.months)} /></strong></p>
          <p className="muted">{t("Try fewer of them, or different dates.")}</p>
        </Empty>
      ) : (
        <Form action={`${p.urls.self}${location.search}`} className="idea-form">
          {p.decision ? <input type="hidden" name="decision" value={p.decision.code} /> : <><input type="hidden" name="start" value={p.start} /><input type="hidden" name="end" value={p.end} /></>}
          <div className="idea-head">
            <h2>{list(p.months)}: {tn("{n} place", "{n} places", p.places.length)}{p.total > p.places.length && <span className="muted">{" "}<T text="of {total} that fit" total={p.total} /></span>}</h2>
            <ul className="idea-legend" aria-label={t("What the shades mean")}>
              {["best", "good", "fair", "avoid"].map((r) => <li key={r}><i className={`is-${r}`} />{t(RATING[r])}</li>)}
            </ul>
          </div>
          {mostly && <p className="muted small">{starters === p.places.length ? t("Starter notes, not yet checked against sources.") : t("Starter notes, not yet checked against sources, except where a card names its sources.")}</p>}
          <ul className="idea-list">
            {p.places.map((d) => {
              const on = picked.has(d.id);
              return (
                <li key={d.id} className={`card idea${on ? " picked" : ""}`}>
                  <div className="idea-top">
                    <div>
                      <h3>{d.name}</h3>
                      <span className="muted small">{d.country_name} · {d.cost_label}{d.been && ` · ${t("you've been to this country")}`}</span>
                    </div>
                    <span className={`idea-badge is-${d.rating}`}>{t(RATING[d.rating])}</span>
                  </div>
                  <p>{d.pitch}</p>
                  <ul className="idea-why">
                    {d.reasons.map((r) => <li key={r}><Icon name="tick" /> {r[0].toUpperCase() + r.slice(1)}</li>)}
                    {d.highlight && <li><Icon name="star" /> {d.highlight}</li>}
                  </ul>
                  <Year year={d.year} asked={asked} />
                  {d.climate && <p className="muted small">{d.climate}</p>}
                  {(d.sources.length > 0 || !mostly) && (
                    <p className="muted small idea-src">
                      {d.sources.length
                        ? <><T text="Checked {checked}:" checked={d.checked} />{" "}{d.sources.slice(0, 3).map((s, i) => <span key={s.url}>{i > 0 && ", "}<a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a></span>)}</>
                        : t("Starter notes, not yet checked against sources.")}
                    </p>
                  )}
                  {d.taken ? <p className="muted small"><Icon name="tick" />{" "}{t("Already an option")}</p> : (
                    <label className="idea-pick">
                      <input type="checkbox" name="place" value={d.id} checked={on} disabled={!on && picked.size >= room} onChange={() => pick(d.id)} />
                      {p.decision ? t("Add as an option") : t("Weigh this one")}
                    </label>
                  )}
                </li>
              );
            })}
          </ul>
          <div className={`idea-go${picked.size ? " on" : ""}`}>
            <span className="muted small">{picked.size ? t("{size} chosen.", { size: picked.size }) : t("Choose up to {room}.", { room })}{" "}{t("Nothing is planned or booked: they become options to compare.")}</span>
            <button type="submit" className="button" disabled={!picked.size}>{p.decision ? t("Add to the decision") : t("Compare these")}</button>
          </div>
        </Form>
      )}
      <p className="muted small">{t("Seasons shift and festivals move, so check dates before you book. Notes come from Vagemo's season bank: about places, never about anyone's plans.")}</p>
    </div>
  );
}
