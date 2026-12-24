/* Where friends have been: their countries on one map, who has been to each,
   asking them what they'd recommend, and the tips that come back. */
import { useMemo, useState } from "react";
import { BeenMap } from "@/components/BeenMap";
import { Icon } from "@/components/Icon";
import { Dot, Out, PageHead, Prose } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { list, msg, T, t, tn } from "../../../i18n";
import "../../../styles/social.css";
import type { Country } from "./History";

export const wide = true;

interface Who { name: string; username: string; colour: string }
interface Friend extends Who { codes: string[]; cities: { name: string; country: string }[]; compare: string }
interface Tip {
  id: number; country: string; country_name: string; city: string; kind: string; kind_label: string; title: string; body: string; link: string;
  by: string; username: string; colour: string; mine: boolean; request: number | null; date: string; saved?: boolean;
}
interface Question { id: number; who: Who; country: string; country_name: string; city: string; message: string; status: "open" | "answered" | "declined"; date: string }
interface Props {
  countries: Country[]; off_map: Record<string, [number, number]>; mine: string[]; sharing: boolean; friends: Friend[]; quiet: number;
  tips: Tip[]; kinds: [string, string][]; inbox: Question[]; sent: Question[]; urls: { history: string; people: string };
}

const STATUS = { open: msg("Waiting"), answered: msg("Answered"), declined: msg("Nothing to add") };
const place = (city: string, country: string) => (city ? t("{city}, {country}", { city, country }) : country);

function TipCard({ tip }: { tip: Tip }) {
  return (
    <li className="tip">
      <span className="tip-head">
        <b>{tip.link ? <Out href={tip.link}>{tip.title}</Out> : tip.title}</b>
        <span className="tag">{tip.kind_label}</span>
        <span className="muted small">{place(tip.city, tip.country_name)} · {tip.mine ? t("you") : tip.by}</span>
        {tip.mine && <PostButton to="" data={{ do: "tip_delete", id: tip.id }} confirm={t("Remove this tip?")} className="link danger">{t("Remove")}</PostButton>}
        {!tip.mine && (tip.saved
          ? <span className="muted small">{t("In your starred places")}</span>
          : <PostButton to="" data={{ do: "tip_save", id: tip.id }} className="link">{t("Save to my places")}</PostButton>)}
      </span>
      <Prose text={tip.body} links />
    </li>
  );
}

function TipFields({ kinds, city = "" }: { kinds: [string, string][]; city?: string }) {
  return (
    <>
      <label>{t("What kind")}<select name="kind" defaultValue="do">{kinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></label>
      <label>{t("Its name")}<input name="title" maxLength={120} required placeholder={t("A restaurant, a walk, a neighbourhood")} /></label>
      <label>{t("City (optional)")}<input name="city" maxLength={120} defaultValue={city} /></label>
      <label>{t("Link (optional)")}<input name="link" type="url" maxLength={200} placeholder="https://" /></label>
      <label className="full">{t("Why")}<textarea name="body" rows={2} maxLength={1000} placeholder={t("What makes it worth it, when to go, what to order")} /></label>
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
      <PageHead title={t("Where friends have been")}>
        <span className="muted small">{sharing ? t("They can see your list too") : t("Your own list is private")}</span>
      </PageHead>

      {inbox.length > 0 && (
        <section>
          <h2>{t("Questions for you")}</h2>
          {inbox.map((q) => (
            <div className="card question" key={q.id}>
              <b><Dot colour={q.who.colour} />{q.who.name}</b> <span className="muted small">{t("asks about {place}", { place: place(q.city, q.country_name) })}</span>
              <blockquote>{q.message}</blockquote>
              <Form className="form tip-form" keepScroll>
                <input type="hidden" name="do" value="tip" />
                <input type="hidden" name="request" value={q.id} />
                <TipFields kinds={kinds} city={q.city} />
                <div className="form-actions full">
                  <button type="submit" className="button">{t("Send this tip")}</button>
                  <PostButton to="" data={{ do: "decline", request: q.id }} className="link">{t("Nothing to add")}</PostButton>
                </div>
              </Form>
              <p className="muted small">{t("{name} sees your answer, and so does anyone who can see where you've been. You can add more tips below afterwards.", { name: q.who.name })}</p>
            </div>
          ))}
        </section>
      )}

      {friends.length > 0 ? (
        <>
          <ul className="social-people">
            <li><button type="button" className="been-chip" aria-pressed={who === null} onClick={() => setWho(null)}>{t("All friends")}</button></li>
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
              words={{ theirs: who ? t("new to you") : t("a friend has been"), both: t("you too") }} label={t("World map of the countries your friends have been to")}>
              <ul className="legend been-legend">
                <li><span className="swatch theirs" />{who ? t("Only {name}", { name: shown[0]?.name }) : t("Friends, not you")}</li>
                <li><span className="swatch both" />{t("You too")}</li>
              </ul>
            </BeenMap>
            <div className="card social-side">
              {code ? (
                <>
                  <h2>{names[code] ?? code}</h2>
                  {here.length === 0 && <p className="muted">{mine.includes(code) ? t("None of your friends has this on their list, but you've been.") : t("None of your friends has this on their list.")}</p>}
                  <ul>
                    {here.map((f) => {
                      const cities = f.cities.filter((c) => c.country === code).map((c) => c.name);
                      const asked = waiting.has(`${f.username}|${code}`);
                      return (
                        <li key={f.username} className="social-row">
                          <span className="social-row-main">
                            <b><Dot colour={f.colour} />{f.name}</b>
                            {cities.length > 0 && <span className="muted small">{list(cities)}</span>}
                          </span>
                          {asked ? <span className="muted small">{t("Asked")}</span>
                            : <button type="button" className="button secondary small" aria-expanded={asking === f.username} onClick={() => setAsking(asking === f.username ? null : f.username)}>{t("Ask for tips")}</button>}
                          {asking === f.username && !asked && (
                            <Form className="form social-ask" keepScroll>
                              <input type="hidden" name="do" value="ask" />
                              <input type="hidden" name="username" value={f.username} />
                              <input type="hidden" name="country" value={code} />
                              <textarea name="message" rows={2} maxLength={500} required aria-label={t("Your question for {name}", { name: f.name })}
                                placeholder={t("We're thinking of {country} in spring. Where would you stay, and what's worth the trip?", { country: names[code] })} />
                              {cities.length > 0 && (
                                <select name="city" defaultValue="" aria-label={t("About a city")}>
                                  <option value="">{t("Anywhere in {country}", { country: names[code] })}</option>
                                  {cities.map((c) => <option key={c}>{c}</option>)}
                                </select>
                              )}
                              <div className="form-actions"><button type="submit" className="button small">{t("Send to {name}", { name: f.name })}</button></div>
                            </Form>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                  {tipsHere.length > 0 && <><h3>{t("Tips")}</h3><ul>{tipsHere.map((t) => <TipCard key={t.id} tip={t} />)}</ul></>}
                </>
              ) : (
                <>
                  <h2>{who ? shown[0]?.name : tn("{n} friend", "{n} friends", friends.length)}</h2>
                  <p className="muted">
                    {tn("{n} country, {fresh} of them new to you.", "{n} countries, {fresh} of them new to you.", Object.keys(states).length, { fresh })}{" "}
                    {t("Tap a country to see who's been and ask what they'd recommend.")}
                  </p>
                  {who && shown[0] && <p><a href={shown[0].compare}>{t("Compare your map with {name}'s", { name: shown[0].name })}</a></p>}
                </>
              )}
            </div>
          </div>
        </>
      ) : (
        <p className="card been-start">
          <Icon name="globe" />
          <span>
            {t("Nobody you follow shares where they've been yet.")}{" "}
            {quiet > 0 && <>{tn("{n} person you follow hasn't shared a list.", "{n} people you follow haven't shared a list.", quiet)}{" "}</>}
            <T text="It's each person's choice, on their own <a>Been there</a> page. Follow people on <b>People</b>." a={<a href={urls.history} />} b={<a href={urls.people} />} />
          </span>
        </p>
      )}

      {sent.length > 0 && (
        <section>
          <h2>{t("Your questions")}</h2>
          <ul className="been-list card">
            {sent.map((q) => (
              <li key={q.id}>
                <details open={q.status === "answered"}>
                  <summary>
                    <b>{q.country_name}</b><span className="muted small">{t("to {name}", { name: q.who.name })}</span>
                    <span className="tag">{t(STATUS[q.status])}</span>
                    <span className="muted small been-note">{q.message}</span>
                  </summary>
                  {answers(q).length > 0
                    ? <ul className="social-rows">{answers(q).map((t) => <TipCard key={t.id} tip={t} />)}</ul>
                    : q.status === "open"
                      ? <p><PostButton to="" data={{ do: "withdraw", request: q.id }} className="link">{t("Take the question back")}</PostButton></p>
                      : <p className="muted small">{t("No tips this time.")}</p>}
                </details>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>{t("Tips")}</h2>
        <p className="muted small">
          <T text="From friends who share where they've been, and your own. They also count in <b>Where next</b>: a place friends know scores a little higher." b={<b />} />
        </p>
        {tips.length > 0
          ? <ul className="social-rows card">{tips.map((t) => <TipCard key={t.id} tip={t} />)}</ul>
          : <p className="muted">{t("None yet. Ask a friend about a country on the map, or leave one of your own.")}</p>}
        <details className="been-paste">
          <summary>{t("Leave a tip of your own")}</summary>
          <Form className="form tip-form card" keepScroll>
            <input type="hidden" name="do" value="tip" />
            <label>{t("Country")}<select name="country" required defaultValue={code ?? ""}>
              <option value="" disabled>{t("Choose…")}</option>
              {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select></label>
            <TipFields kinds={kinds} />
            <div className="form-actions full"><button type="submit" className="button secondary">{t("Save tip")}</button></div>
            <p className="muted small full">{sharing ? t("People you let follow you can read it.") : <T text="Only you see it for now: friends see your tips once you share your list on <a>Been there</a>." a={<a href={urls.history} />} />}</p>
          </Form>
        </details>
      </section>
    </div>
  );
}
