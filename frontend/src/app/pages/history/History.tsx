/* Where you've been: countries and cities on the world map, how much of the
   world that is, and how it compares with friends. Tick countries on the map
   or in the list; nothing is saved until "Save". */
import { useMemo, useState } from "react";
import { BeenMap } from "@/components/BeenMap";
import { FormErrors, PlacePicker, type DjangoForm } from "@/components/Form";
import { Icon } from "@/components/Icon";
import { PageHead } from "@/components/bits";
import { useSome } from "@/components/some";
import { ShareCard } from "@/components/ShareCard";
import { INK } from "@/lib/sharecard";
import { Form, PostButton, notify } from "@/lib/router";
import { msg, T, t, tn } from "../../../i18n";

export const wide = true;

export interface Country { code: string; name: string; continent: string; sovereign: boolean }
interface Been { status: "visited" | "lived"; year: number | null; note: string; added: boolean; from_plans: boolean; cities: string[] }
interface City { id: number | null; name: string; country: string; from_plans: boolean }
export interface Stats {
  places: number; countries: number; territories: number; world: number; percent: number; continents: number;
  by_continent: { key: string; name: string; been: number; total: number; places: number }[];
}
interface Friend {
  name: string; username: string; colour: string; url: string;
  count: number; both: number; new_to_me: number; alike: number; together: number; together_percent: number;
}
interface Props {
  countries: Country[]; continents: [string, string][]; off_map: Record<string, [number, number]>;
  been: Record<string, Been>; cities: City[]; stats: Stats; sharing: boolean;
  friends: Friend[]; quiet: number; city_form: DjangoForm; urls: { people: string };
}

const WORDS = { visited: msg("been there"), lived: msg("lived there"), fresh: msg("not saved yet"), going: msg("will be removed") };
const flat = (s: string) => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

export default function History({ countries, continents, off_map, been, cities, stats, sharing, friends, quiet, city_form, urls }: Props) {
  const saved = useMemo(() => new Set(Object.keys(been).filter((c) => been[c].added)), [been]);
  const [ticked, setTicked] = useState(saved);
  const [seen, setSeen] = useState(been);
  if (seen !== been) { setSeen(been); setTicked(saved); }  // the server's answer replaces what was pending
  const some = useSome(friends, (f) => f.name, 8, 9);
  const [query, setQuery] = useState("");
  const [only, setOnly] = useState(false);

  const names = useMemo(() => Object.fromEntries(countries.map((c) => [c.code, c.name])), [countries]);
  const fixed = (code: string) => !!been[code] && !been[code].added;  // from plans or a city: not ours to untick
  const isBeen = (code: string) => ticked.has(code) || fixed(code);
  const added = [...ticked].filter((c) => !saved.has(c));
  const dropped = [...saved].filter((c) => !ticked.has(c));
  const dirty = added.length + dropped.length;

  const toggle = (code: string) => {
    if (fixed(code)) {
      notify(been[code].from_plans
        ? t("{country} comes from a trip in your plans, so it stays.", { country: names[code] })
        : t("{country} comes from a city you added, so it stays.", { country: names[code] }), "info");
      return;
    }
    setTicked((old) => { const next = new Set(old); if (!next.delete(code)) next.add(code); return next; });
  };

  const states = useMemo(() => {
    const out: Record<string, string> = {};
    for (const c of countries) {
      if (fixed(c.code)) out[c.code] = been[c.code].status;
      else if (ticked.has(c.code)) out[c.code] = saved.has(c.code) ? been[c.code].status : "fresh";
      else if (saved.has(c.code)) out[c.code] = "going";
    }
    return out;
  }, [countries, been, ticked, saved]);  // eslint-disable-line react-hooks/exhaustive-deps

  const q = flat(query.trim());
  const shown = countries.filter((c) => (!q || flat(c.name).includes(q) || c.code.toLowerCase() === q) && (!only || isBeen(c.code)));
  const mine = countries.filter((c) => been[c.code]);
  const empty = stats.places === 0 && !dirty;

  // The picture to post: what is saved, not what is still being ticked.
  const card = () => {
    const lived = mine.some((c) => been[c.code].status === "lived");
    return {
      kicker: t("Where I've been"),
      title: tn("{n} country and counting", "{n} countries and counting", stats.countries),
      numbers: [
        [String(stats.countries), tn("country", "countries", stats.countries)],
        [`${stats.percent}%`, t("of the world")],
        [String(stats.continents), tn("continent", "continents", stats.continents)],
      ] as [string, string][],
      fills: Object.fromEntries(mine.map((c) => [c.code, been[c.code].status === "lived" ? INK.lived : INK.been])),
      offMap: off_map,
      legend: lived ? [[INK.been, t("Been")], [INK.lived, t("Lived")]] as [string, string][] : undefined,
      items: mine.map((c) => c.name),
      more: (n: number) => t("and {n} more", { n }),
    };
  };

  return (
    <div className="been">
      <PageHead title={t("Where you've been")}>
        <span className="muted small">{sharing ? t("Shared with people you let follow you") : t("Only you see this")}</span>
        {stats.places > 0 && <ShareCard filename="where-ive-been" build={card} />}
      </PageHead>
      {been.GB && (
        <p className="card small">{t("The United Kingdom now counts as four countries. Tick the ones you've been to (England, Scotland, Wales, Northern Ireland) and the old tick goes away.")}</p>
      )}

      <div className="been-top">
        <div className="been-numbers card">
          <p className="been-big"><strong>{stats.countries}</strong><span>{tn("country", "countries", stats.countries)}</span></p>
          <p className="been-big"><strong>{stats.percent}%</strong><span>{t("of the world")}</span></p>
          <p className="been-big"><strong>{stats.continents}</strong><span>{tn("continent", "continents", stats.continents)}</span></p>
          {stats.territories > 0 && <p className="muted small been-also">{tn("and {n} territory: {places} places in all", "and {n} territories: {places} places in all", stats.territories, { places: stats.places })}</p>}
          <ul className="been-bars">
            {/* A continent with no countries of its own (Antarctica) still
                counts above once visited, so it has a row here too. */}
            {stats.by_continent.filter((r) => r.total || r.places).map((r) => (
              <li key={r.key}>
                <span>{r.name}</span>
                {r.total
                  ? <span className="been-bar" role="img" aria-label={t("{been} of {total} countries", { been: r.been, total: r.total })}><i style={{ width: `${(100 * r.been) / r.total}%` }} /></span>
                  : <span className="been-bar full" role="img" aria-label={t("visited")}><i style={{ width: "100%" }} /></span>}
                <span className="muted small">{r.total ? `${r.been}/${r.total}` : t("visited")}</span>
              </li>
            ))}
          </ul>
        </div>

        <BeenMap states={states} names={names} offMap={off_map} words={Object.fromEntries(Object.entries(WORDS).map(([k, v]) => [k, t(v)]))} onPick={toggle} label={t("World map of the countries you've been to")}>
          <ul className="legend been-legend">
            <li><span className="swatch visited" />{t("Been")}</li>
            <li><span className="swatch lived" />{t("Lived")}</li>
            {dirty > 0 && <li><span className="swatch fresh" />{t("Not saved yet")}</li>}
          </ul>
        </BeenMap>
      </div>

      {empty && (
        <p className="card been-start">
          <Icon name="globe" />{" "}{t("Tap countries on the map, tick them in the list, or paste a list you already keep somewhere. Trips from your plans are added here by themselves once they've started.")}
        </p>
      )}

      {dirty > 0 && (
        <Form className="been-save" keepScroll>
          <input type="hidden" name="do" value="set" />
          {[...ticked].map((c) => <input key={c} type="hidden" name="codes" value={c} />)}
          <span>
            {added.length > 0 && <b><T text="{count} to add" count={added.length} /></b>}{added.length > 0 && dropped.length > 0 && ", "}
            {dropped.length > 0 && <b><T text="{count} to remove" count={dropped.length} /></b>}
          </span>
          <button type="button" className="link" onClick={() => setTicked(saved)}>{t("Undo")}</button>
          <button type="submit" className="button">{t("Save")}</button>
        </Form>
      )}

      <section className="been-pick">
        <div className="been-pick-head">
          <h2>{t("Countries and territories")}</h2>
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Find a country")} aria-label={t("Find a country")} />
          <label className="check"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />{" "}{t("Only where I've been")}</label>
        </div>
        {continents.map(([key, label]) => {
          const rows = shown.filter((c) => c.continent === key);
          if (!rows.length) return null;
          const all = countries.filter((c) => c.continent === key);
          const total = stats.by_continent.find((r) => r.key === key)?.total ?? 0;
          return (
            <div className="been-continent" key={key}>
              {/* Countries only, as in the bars above; territories are listed but not counted. */}
              <h3>{label}{total > 0 && <span className="muted small">{" "}{all.filter((c) => c.sovereign && isBeen(c.code)).length} {t("of {total}", { total })}</span>}</h3>
              <div className="been-chips">
                {rows.map((c) => (
                  <button type="button" key={c.code} aria-pressed={isBeen(c.code)} onClick={() => toggle(c.code)}
                    className={`been-chip ${states[c.code] ?? ""}${c.sovereign ? "" : " territory"}`}
                    title={fixed(c.code) ? t("From your plans or a city you added") : undefined}>
                    {isBeen(c.code) && <Icon name="tick" />}{c.name}
                  </button>
                ))}
              </div>
            </div>
          );
        })}
        {!shown.length && <p className="empty"><T text="Nothing matches “{query}”." query={query} /></p>}
        <details className="been-paste">
          <summary>{t("Paste a list instead")}</summary>
          <Form className="form">
            <input type="hidden" name="do" value="import" />
            <label htmlFor="been-text">{t("One country a line, or separated by commas. Add cities in brackets: “Sweden (Stockholm)”.")}</label>
            <textarea id="been-text" name="text" rows={5} />
            <div className="form-actions"><button type="submit" className="button secondary">{t("Add these")}</button></div>
          </Form>
        </details>
      </section>

      {mine.length > 0 && (
        <section>
          <h2>{t("More about each one")}</h2>
          <p className="muted small">{t("Optional, and only ever for you: where you lived, the first year you went, a note.")}</p>
          <ul className="been-list card">
            {mine.map((c) => {
              const b = been[c.code];
              return (
                <li key={c.code}>
                  <details>
                    <summary>
                      <b>{c.name}</b>
                      {b.status === "lived" && <span className="tag">{t("Lived")}</span>}
                      {b.year && <span className="muted small"><T text="since {year}" year={b.year} /></span>}
                      <span className="muted small been-note">{[b.note, ...b.cities.filter((n) => !b.note.includes(n))].filter(Boolean).join(" · ")}</span>
                      {b.from_plans && <span className="muted small">{t("from your plans")}</span>}
                    </summary>
                    <Form className="been-detail" keepScroll>
                      <input type="hidden" name="do" value="describe" />
                      <input type="hidden" name="code" value={c.code} />
                      <label>{t("How")}<select name="status" defaultValue={b.status}><option value="visited">{t("Visited")}</option><option value="lived">{t("Lived there")}</option></select></label>
                      <label>{t("First year")}<input name="year" inputMode="numeric" pattern="[0-9]{4}" defaultValue={b.year ?? ""} placeholder="2019" /></label>
                      <label className="grow">{t("Note")}<input name="note" maxLength={200} defaultValue={b.note} placeholder={t("Cities, regions, a memory")} /></label>
                      <button type="submit" className="button secondary small">{t("Save")}</button>
                    </Form>
                  </details>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <section className="been-cities">
        <h2>{t("Cities")}</h2>
        {cities.length > 0 ? (
          <ul className="been-chips">
            {cities.map((c) => (
              <li key={`${c.id}-${c.name}-${c.country}`} className="been-chip city">
                {c.name}<span className="muted small">{names[c.country] ?? c.country}</span>
                {c.id !== null
                  ? <PostButton to="" data={{ do: "city_remove", id: c.id }} className="link" aria-label={t("Remove {name}", { name: c.name })}><Icon name="close" /></PostButton>
                  : <span className="muted small" title={t("From your plans")}>·</span>}
              </li>
            ))}
          </ul>
        ) : <p className="muted">{t("None yet. Adding a city ticks its country too.")}</p>}
        <Form className="card form been-city-form" keepScroll>
          <input type="hidden" name="do" value="city_add" />
          <FormErrors form={city_form} />
          <PlacePicker form={city_form} label={t("Add a city")} />
          <div className="form-actions"><button type="submit" className="button secondary">{t("Add city")}</button></div>
        </Form>
      </section>

      <section className="been-friends">
        <h2>{t("You and your friends")}</h2>
        <div className="card been-share">
          <div>
            <b>{sharing ? t("Your list is shared") : t("Your list is private")}</b>
            <p className="muted small">
              {sharing
                ? t("People you let follow you can see your countries and cities and compare them with theirs. Never your notes or years. Starred places you have been to are shown to them as tips too.")
                : t("Share it and the people you let follow you can compare their map with yours. Countries and cities only, never notes or years. Sharing also shows them, as tips, the starred places you have been to.")}
            </p>
          </div>
          <PostButton to="" data={{ do: "sharing", on: sharing ? 0 : 1 }} className={sharing ? "button secondary" : "button"}>
            {sharing ? t("Make it private") : t("Share with followers")}
          </PostButton>
        </div>
        {friends.length > 0 ? (
          <>{some.search}
          <ul className="been-friend-list">
            {some.rows.map((f) => (
              <li key={f.username}>
                <a className="card been-friend" href={f.url}>
                  <span className="avatar" style={{ background: f.colour }}>{f.name[0]}</span>
                  <span className="been-friend-main">
                    <b>{f.name}</b>
                    <span className="muted small"><T text="{count} · {both} in common · {new_to_me} new to you" count={tn("{n} place", "{n} places", f.count)} both={f.both} new_to_me={f.new_to_me} /></span>
                  </span>
                  <span className="been-alike"><strong>{f.alike}%</strong><span className="muted small">{t("alike")}</span></span>
                  <span className="been-alike"><strong>{f.together_percent}%</strong><span className="muted small">{t("of the world together")}</span></span>
                </a>
              </li>
            ))}
          </ul>
          {some.more}</>
        ) : (
          <p className="muted">
            {t("Nobody to compare with yet.")}{" "}{quiet > 0
              ? tn("{n} person you follow hasn't shared a list.", "{n} people you follow haven't shared a list.", quiet)
              : <><T text="Follow people on <a>People</a>, and ask them to share theirs." a={<a href={urls.people} />} /></>}
          </p>
        )}
      </section>
    </div>
  );
}
