/* Where friends have been: their countries on one map, who has been to each,
   asking them what they'd recommend, and the tips that come back. */
import { useMemo, useState } from "react";
import { BeenMap } from "@/components/BeenMap";
import { Icon } from "@/components/Icon";
import { Dot, Out, PageHead, Prose, plural } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import "../../../styles/social.css";
import type { Country } from "./History";

export const wide = true;

interface Who { name: string; username: string; colour: string }
interface Friend extends Who { codes: string[]; cities: { name: string; country: string }[]; compare: string }
interface Tip {
  id: number; country: string; country_name: string; city: string; kind: string; kind_label: string; title: string; body: string; link: string;
  by: string; username: string; colour: string; mine: boolean; request: number | null; date: string;
}
interface Question { id: number; who: Who; country: string; country_name: string; city: string; message: string; status: "open" | "answered" | "declined"; date: string }
interface Props {
  countries: Country[]; off_map: Record<string, [number, number]>; mine: string[]; sharing: boolean; friends: Friend[]; quiet: number;
  tips: Tip[]; kinds: [string, string][]; inbox: Question[]; sent: Question[]; urls: { history: string; people: string };
}

const STATUS = { open: "Waiting", answered: "Answered", declined: "Nothing to add" };

function TipCard({ tip }: { tip: Tip }) {
  return (
    <li className="tip">
      <span className="tip-head">
        <b>{tip.link ? <Out href={tip.link}>{tip.title}</Out> : tip.title}</b>
        <span className="tag">{tip.kind_label}</span>
        <span className="muted small">{[tip.city, tip.country_name].filter(Boolean).join(", ")} · {tip.mine ? "you" : tip.by}</span>
        {tip.mine && <PostButton to="" data={{ do: "tip_delete", id: tip.id }} confirm="Remove this tip?" className="link danger">Remove</PostButton>}
      </span>
      <Prose text={tip.body} links />
    </li>
  );
}

function TipFields({ kinds, city = "" }: { kinds: [string, string][]; city?: string }) {
  return (
    <>
      <label>What kind<select name="kind" defaultValue="do">{kinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></label>
      <label>Its name<input name="title" maxLength={120} required placeholder="A restaurant, a walk, a neighbourhood" /></label>
      <label>City (optional)<input name="city" maxLength={120} defaultValue={city} /></label>
      <label>Link (optional)<input name="link" type="url" maxLength={200} placeholder="https://" /></label>
      <label className="full">Why<textarea name="body" rows={2} maxLength={1000} placeholder="What makes it worth it, when to go, what to order" /></label>
    </>
  );
}

export default function Friends({ countries, off_map, mine, sharing, friends, quiet, tips, kinds, inbox, sent, urls }: Props) {
  const [who, setWho] = useState<string | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const names = useMemo(() => Object.fromEntries(countries.map((c) => [c.code, c.name])), [countries]);
  const shown = useMemo(() => (who ? friends.filter((f) => f.username === who) : friends), [friends, who]);
  const states = useMemo(() => {
    const out: Record<string, string> = {};
    const me = new Set(mine);
    for (const f of shown) for (const c of f.codes) out[c] = me.has(c) ? "both" : "theirs";
    return out;
  }, [shown, mine]);
  const waiting = useMemo(() => new Set(sent.filter((q) => q.status === "open").map((q) => `${q.who.username}|${q.country}`)), [sent]);
  const here = code ? friends.filter((f) => f.codes.includes(code)) : [];
  const tipsHere = code ? tips.filter((t) => t.country === code) : [];
  const pick = (c: string) => { setCode(c); setAsking(null); };
  const fresh = Object.values(states).filter((s) => s === "theirs").length;
  const answers = (q: Question) => tips.filter((t) => t.request === q.id);

  return (
    <div className="been">
      <PageHead title="Where friends have been">
        <span className="muted small">{sharing ? "They can see your list too" : "Your own list is private"}</span>
      </PageHead>

      {inbox.length > 0 && (
        <section>
          <h2>Questions for you</h2>
          {inbox.map((q) => (
            <div className="card question" key={q.id}>
              <b><Dot colour={q.who.colour} />{q.who.name}</b> <span className="muted small">asks about {[q.city, q.country_name].filter(Boolean).join(", ")}</span>
              <blockquote>{q.message}</blockquote>
              <Form className="form tip-form" keepScroll>
                <input type="hidden" name="do" value="tip" />
                <input type="hidden" name="request" value={q.id} />
                <TipFields kinds={kinds} city={q.city} />
                <div className="form-actions full">
                  <button type="submit" className="button">Send this tip</button>
                  <PostButton to="" data={{ do: "decline", request: q.id }} className="link">Nothing to add</PostButton>
                </div>
              </Form>
              <p className="muted small">{q.who.name} sees your answer, and so does anyone who can see where you've been. You can add more tips below afterwards.</p>
            </div>
          ))}
        </section>
      )}

      {friends.length > 0 ? (
        <>
          <ul className="social-people">
            <li><button type="button" className="been-chip" aria-pressed={who === null} onClick={() => setWho(null)}>All friends</button></li>
            {friends.map((f) => (
              <li key={f.username}>
                <button type="button" className="been-chip" aria-pressed={who === f.username} onClick={() => setWho(who === f.username ? null : f.username)}>
                  <Dot colour={f.colour} />{f.name}<span className="muted small">{f.codes.length}</span>
                </button>
              </li>
            ))}
          </ul>
          <div className="social-top">
            <BeenMap states={states} names={names} offMap={off_map} onPick={pick}
              words={{ theirs: who ? "new to you" : "a friend has been", both: "you too" }} label="World map of the countries your friends have been to">
              <ul className="legend been-legend">
                <li><span className="swatch theirs" />{who ? `Only ${shown[0]?.name}` : "Friends, not you"}</li>
                <li><span className="swatch both" />You too</li>
              </ul>
            </BeenMap>
            <div className="card social-side">
              {code ? (
                <>
                  <h2>{names[code] ?? code}</h2>
                  {here.length === 0 && <p className="muted">None of your friends has this on their list{mine.includes(code) ? ", but you've been." : "."}</p>}
                  <ul>
                    {here.map((f) => {
                      const cities = f.cities.filter((c) => c.country === code).map((c) => c.name);
                      const asked = waiting.has(`${f.username}|${code}`);
                      return (
                        <li key={f.username} className="social-row">
                          <span className="social-row-main">
                            <b><Dot colour={f.colour} />{f.name}</b>
                            {cities.length > 0 && <span className="muted small">{cities.join(", ")}</span>}
                          </span>
                          {asked ? <span className="muted small">Asked</span>
                            : <button type="button" className="button secondary small" aria-expanded={asking === f.username} onClick={() => setAsking(asking === f.username ? null : f.username)}>Ask for tips</button>}
                          {asking === f.username && !asked && (
                            <Form className="form social-ask" keepScroll>
                              <input type="hidden" name="do" value="ask" />
                              <input type="hidden" name="username" value={f.username} />
                              <input type="hidden" name="country" value={code} />
                              <textarea name="message" rows={2} maxLength={500} required aria-label={`Your question for ${f.name}`}
                                placeholder={`We're thinking of ${names[code]} in spring. Where would you stay, and what's worth the trip?`} />
                              {cities.length > 0 && (
                                <select name="city" defaultValue="" aria-label="About a city">
                                  <option value="">Anywhere in {names[code]}</option>
                                  {cities.map((c) => <option key={c}>{c}</option>)}
                                </select>
                              )}
                              <div className="form-actions"><button type="submit" className="button small">Send to {f.name}</button></div>
                            </Form>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                  {tipsHere.length > 0 && <><h3>Tips</h3><ul>{tipsHere.map((t) => <TipCard key={t.id} tip={t} />)}</ul></>}
                </>
              ) : (
                <>
                  <h2>{who ? shown[0]?.name : plural(friends.length, "friend")}</h2>
                  <p className="muted">
                    {plural(Object.keys(states).length, "country", "countries")}, {fresh} of them new to you.
                    Tap a country to see who's been and ask what they'd recommend.
                  </p>
                  {who && shown[0] && <p><a href={shown[0].compare}>Compare your map with {shown[0].name}'s</a></p>}
                </>
              )}
            </div>
          </div>
        </>
      ) : (
        <p className="card been-start">
          <Icon name="globe" />
          <span>
            Nobody you follow shares where they've been yet{quiet > 0 && ` (${plural(quiet, "person", "people")} you follow could)`}.
            It's each person's choice, on their own <a href={urls.history}>Been there</a> page. Follow people on <a href={urls.people}>People</a>.
          </span>
        </p>
      )}

      {sent.length > 0 && (
        <section>
          <h2>Your questions</h2>
          <ul className="been-list card">
            {sent.map((q) => (
              <li key={q.id}>
                <details open={q.status === "answered"}>
                  <summary>
                    <b>{q.country_name}</b><span className="muted small">to {q.who.name}</span>
                    <span className="tag">{STATUS[q.status]}</span>
                    <span className="muted small been-note">{q.message}</span>
                  </summary>
                  {answers(q).length > 0
                    ? <ul className="social-rows">{answers(q).map((t) => <TipCard key={t.id} tip={t} />)}</ul>
                    : q.status === "open"
                      ? <p><PostButton to="" data={{ do: "withdraw", request: q.id }} className="link">Take the question back</PostButton></p>
                      : <p className="muted small">No tips this time.</p>}
                </details>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>Tips</h2>
        <p className="muted small">
          From friends who share where they've been, and your own. They also count in <b>Where next</b>: a place friends know scores a little higher.
        </p>
        {tips.length > 0
          ? <ul className="social-rows card">{tips.map((t) => <TipCard key={t.id} tip={t} />)}</ul>
          : <p className="muted">None yet. Ask a friend about a country on the map, or leave one of your own.</p>}
        <details className="been-paste">
          <summary>Leave a tip of your own</summary>
          <Form className="form tip-form card" keepScroll>
            <input type="hidden" name="do" value="tip" />
            <label>Country<select name="country" required defaultValue={code ?? ""}>
              <option value="" disabled>Choose…</option>
              {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select></label>
            <TipFields kinds={kinds} />
            <div className="form-actions full"><button type="submit" className="button secondary">Save tip</button></div>
            <p className="muted small full">{sharing ? "People you let follow you can read it." : <>Only you see it for now: friends see your tips once you share your list on <a href={urls.history}>Been there</a>.</>}</p>
          </Form>
        </details>
      </section>
    </div>
  );
}
