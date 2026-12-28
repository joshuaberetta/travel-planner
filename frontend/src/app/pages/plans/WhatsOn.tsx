/* What's on: events and meetups near where you are and where you're going, on the days
   you're there. Events come with a link to where they were found; a meetup is someone's
   open invitation, and you say you're in. */
import { useState } from "react";
import { Icon } from "@/components/Icon";
import { KindMark } from "@/components/KindMark";
import { Empty, PageHead } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { list, locale, T, t, tn } from "../../../i18n";
import "../../../styles/history.css";
import "../../../styles/whatson.css";

export const wide = true;

export interface OnRow {
  id: number; title: string; kind: string; summary: string; venue: string; city: string; starts: string; ends: string;
  time: string; price: string; url: string; open: string; claimable: boolean; liked: boolean; mine: boolean; by: string; from_traveller: boolean; organiser: string; featured: boolean;
  friends_only: boolean; people: number; names: string[]; in: boolean;
}
interface Place { city: string; country: string; dates: string; home: boolean; now: boolean; days: number; url: string; events: OnRow[] }
interface Props {
  places: Place[]; kinds: [string, string][]; liked: string[];
  urls: { add: string; meetup: string; new_stay: string; profile: string; provider: string };
  provider: boolean;
}

const at = (iso: string) => new Date(`${iso}T12:00:00`);
const part = (iso: string, options: Intl.DateTimeFormatOptions) => at(iso).toLocaleDateString(locale(), options);
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; } };

function Card({ e, kind }: { e: OnRow; kind: string }) {
  const meetup = e.kind === "meetup";
  return (
    <div className={`on-card${meetup ? " meetup" : ""}${e.liked || meetup ? " liked" : ""}${e.featured ? " featured" : ""}`}>
      <div className="on-day">
        <span>{part(e.starts, { weekday: "short" })}</span>
        <b>{part(e.starts, { day: "numeric" })}</b>
        <span>{part(e.starts, { month: "short" })}</span>
        {e.ends !== e.starts && <span className="on-till">{t("to {date}", { date: part(e.ends, { day: "numeric", month: "short" }) })}</span>}
      </div>
      <div className="on-body">
        <p className="on-kind"><KindMark kind={e.kind} />{meetup ? (e.mine ? t("Your meetup") : t("Meetup · {name}", { name: e.by })) : kind}{e.featured && <span className="on-flag">{t("Featured")}</span>}</p>
        <h3>{e.title}</h3>
        {(e.time || e.venue) && <p className="on-where muted">{[e.time, e.venue].filter(Boolean).join(" · ")}</p>}
        {e.summary && <p className="on-sum">{e.summary}</p>}
        {meetup && e.people > 0 && (
          <p className="on-where">{e.names.length > 0 ? tn("{names} is in", "{names} are in", e.names.length, { names: list(e.names) }) : tn("{n} person is in", "{n} people are in", e.people)}</p>
        )}
        <div className="on-foot">
          {meetup && !e.mine && (e.in
            ? <><span className="bl-yes"><Icon name="tick" />{t("You're in")}</span><PostButton to="" data={{ do: "leave", id: e.id }} className="link muted small">{t("Not after all")}</PostButton></>
            : <PostButton to="" data={{ do: "join", id: e.id }} className="button small">{t("I'm in")}</PostButton>)}
          {e.price && <span className="muted">{e.price}</span>}
          {e.url && <a href={e.open || e.url} target="_blank" rel="noopener noreferrer nofollow">{host(e.url) || t("Read more")}</a>}
          {e.friends_only && <span className="muted small">{t("Friends only")}</span>}
          {e.from_traveller && !e.mine && <span className="muted small">{t("Added by a traveller")}</span>}
          {e.organiser && <span className="muted small">{t("From the organiser · {name}", { name: e.organiser })}</span>}
          {e.claimable && <PostButton to="" data={{ do: "claim", id: e.id }} confirm={t("Ask to be shown as the organiser of “{title}”? We check before it changes.", { title: e.title })} className="link muted small">{t("This is my event")}</PostButton>}
          {e.mine
            ? <PostButton to="" data={{ do: "remove", id: e.id }} danger confirm={t("Take “{title}” off?", { title: e.title })} className="link muted small on-end">{t("Take off")}</PostButton>
            : (meetup || e.from_traveller || e.organiser) && <PostButton to="" data={{ do: "report", id: e.id }} confirm={t("Report “{title}” to the people who run the site?", { title: e.title })} className="link muted small on-end">{t("Report")}</PostButton>}
        </div>
      </div>
    </div>
  );
}

export default function WhatsOn({ places, kinds, liked, urls, provider }: Props) {
  const [only, setOnly] = useState<string | null>(null);
  const label = Object.fromEntries(kinds);
  const there = new Set(places.flatMap((p) => p.events.map((e) => e.kind)));
  const chips = kinds.filter(([k]) => there.has(k));
  const total = places.reduce((n, p) => n + p.events.length, 0);
  return (
    <div className="whats-on">
      <PageHead title={t("What's on")}>
        <a className="button secondary small" href={urls.meetup}><KindMark kind="meetup" className="icon" />{t("Host a meetup")}</a>
        <a className="button secondary small" href={urls.add}><Icon name="plus" />{t("Add an event")}</a>
      </PageHead>
      <p className="lede">{t("Concerts, festivals, markets and meetups where you are and where you're going, on the days you're there. Events are looked up for the places in your plans, each with a link to where it was found.")}</p>

      <details className="on-likes card">
        <summary>{liked.length > 0 ? t("What you like: {kinds}", { kinds: list(liked.map((k) => label[k] ?? k)) }) : t("Choose what you like, and it comes first")}</summary>
        <Form>
          <input type="hidden" name="do" value="kinds" />
          <div className="on-likes-list">
            {kinds.filter(([k]) => k !== "meetup").map(([k, name]) => (
              <label key={k}><input type="checkbox" name="kind" value={k} defaultChecked={liked.includes(k)} /><KindMark kind={k} />{name}</label>
            ))}
          </div>
          <div><button type="submit" className="button secondary small">{t("Save")}</button></div>
        </Form>
      </details>

      {places.length === 0 && (
        <Empty><T text="Nothing to look up yet. <a>Add a stay</a>, or a home base in <b>your profile</b>, and what's on there shows up here." a={<a href={urls.new_stay} />} b={<a href={urls.profile} />} /></Empty>
      )}

      {chips.length > 1 && (
        <div className="on-chips" role="group" aria-label={t("Show")}>
          <button type="button" className="been-chip" aria-pressed={only === null} onClick={() => setOnly(null)}>{t("Everything")} <span className="muted">{total}</span></button>
          {chips.map(([k, name]) => (
            <button key={k} type="button" className="been-chip" aria-pressed={only === k} onClick={() => setOnly(only === k ? null : k)}><KindMark kind={k} />{name}</button>
          ))}
        </div>
      )}

      {places.map((p) => {
        const rows = p.events.filter((e) => !only || e.kind === only);
        // The long explanation once, on the first empty place; a short line after.
        const firstEmpty = places.find((q) => !q.events.length);
        return (
          <section key={`${p.city}${p.dates}`} className="on-place">
            <div className="on-place-head">
              <h2>{p.url ? <a href={p.url}>{p.city}</a> : p.city}</h2>
              <span className="muted">{p.home ? t("At home, the next few weeks") : p.now ? t("You're here now · {dates}", { dates: p.dates }) : `${p.dates} · ${tn("in {n} day", "in {n} days", p.days)}`}</span>
            </div>
            {rows.length > 0
              ? <ul className="on-list">{rows.map((e) => <li key={e.id}><Card e={e} kind={label[e.kind] ?? ""} /></li>)}</ul>
              : <p className="on-note muted">{only ? t("None of that kind here.") : p === firstEmpty ? t("Nothing found here yet. Places are looked up a few at a time, the soonest stays first, and again as the days get near. Know of something? Add it.") : t("Nothing found here yet.")}</p>}
          </section>
        );
      })}

      <p className="muted small">{provider
        ? <T text="You run events: <a>your organiser page</a> has how often each was shown." a={<a href={urls.provider} />} />
        : <T text="Run events yourself? <a>List them as their organiser</a> and see how many travellers they reach." a={<a href={urls.provider} />} />}</p>
      <p className="muted small">{t("Events are found on the web and can change or be cancelled: check the linked page before you go. Meetups are between the people who join; meet somewhere public.")}</p>
    </div>
  );
}
