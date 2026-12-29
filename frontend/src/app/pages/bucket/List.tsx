/* The bucket list: adventures for someday, your own and the ones friends
   have opened or asked you along on. */
import { around, Avatar, type Card, joining, length, When } from "@/components/BucketBits";
import { useState } from "react";
import { finds } from "@/components/plansview";
import { Icon } from "@/components/Icon";
import { Empty, PageHead } from "@/components/bits";
import { PostButton } from "@/lib/router";
import { list, T, t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

export const wide = true;

interface Props {
  mine: Card[]; done: Card[]; friends: Card[]; audience: number;
  tags: string[]; tag: string;
  urls: { new: string; list: string; timeline: string; ideas: string; people: string };
}

function People({ card }: { card: Card }) {
  const yes = joining(card), asked = card.people.filter((p) => p.status === "invited");
  if (!yes.length && !asked.length) return null;
  return (
    <p className="bl-people">
      <span className="bl-faces">{[...yes, ...asked].map((p) => <Avatar key={p.username} who={p} />)}</span>
      <span className="small">
        {yes.length > 0 && tn("{names} would join", "{names} would join", yes.length, { names: list(yes.map((p) => p.name)) })}
        {yes.length > 0 && asked.length > 0 && " · "}
        {asked.length > 0 && <span className="muted">{tn("{n} asked", "{n} asked", asked.length)}</span>}
      </span>
    </p>
  );
}

function Mine({ card }: { card: Card }) {
  const fit = card.fits[0];
  return (
    <div className="card bl-card">
      <h3><a href={card.url}>{card.title}</a></h3>
      <p className="bl-meta">
        {card.where && <span><Icon name="pin" />{card.where}</span>}
        {length(card) && <span>{length(card)}</span>}
        <span className={card.open ? "bl-tag open" : "bl-tag"}>{card.open ? t("Open to friends") : t("Only you")}</span>
      </p>
      <When card={card} />
      {card.tags.length > 0 && <p className="bl-meta">{card.tags.map((g) => <span key={g} className="bl-tag">{g}</span>)}</p>}
      <People card={card} />
      {card.trip
        ? <p className="bl-fit planned"><Icon name="case" /><span><T text="Being planned: <a>{trip}</a>" a={<a href={card.trip.url} />} trip={card.trip.title} /></span></p>
        : card.needs_length ? <p className="bl-fit muted small"><Icon name="calendar" /><span>{t("Add a length to see where it fits")}</span></p>
        : fit && (
          <p className="bl-fit">
            <Icon name="calendar" />
            <span><T text="Room for it: <b>{dates}</b>" b={<b />} dates={fit.label} /><span className="muted small bl-around">{around(fit)}{card.fits.length > 1 && <> · {tn("and {n} more", "and {n} more", card.fits.length - 1)}</>}</span></span>
          </p>
        )}
    </div>
  );
}

function Theirs({ card }: { card: Card }) {
  const others = joining(card).filter((p) => !p.me);
  return (
    <div className={card.answer === "invited" ? "card bl-card highlight" : "card bl-card"}>
      <p className="bl-by"><Avatar who={card.owner} />
        <span className="small">{card.answer === "invited" ? t("{name} asks if you'd join", { name: card.owner.name }) : card.owner.name}</span>
      </p>
      <h3><a href={card.url}>{card.title}</a></h3>
      <p className="bl-meta">
        {card.where && <span><Icon name="pin" />{card.where}</span>}
        {length(card) && <span>{length(card)}</span>}
        {card.status === "planned" && <span className="bl-tag open">{t("Being planned")}</span>}
      </p>
      <When card={card} />
      {others.length > 0 && <p className="small muted">{tn("{names} would join", "{names} would join", others.length, { names: list(others.map((p) => p.name)) })}</p>}
      <div className="bl-actions">
        {card.answer === "in"
          ? <><span className="bl-yes"><Icon name="tick" />{t("You'd join")}</span>
            <PostButton to="" data={{ do: "leave", code: card.code }} className="link">{t("Take it back")}</PostButton></>
          : <><PostButton to="" data={{ do: "join", code: card.code }} className="button small">{t("I'd join")}</PostButton>
            {card.answer === "invited" && <PostButton to="" data={{ do: "leave", code: card.code }} className="link">{t("Not this one")}</PostButton>}</>}
      </div>
    </div>
  );
}

export default function BucketList({ mine, done, friends, audience, tags, tag, urls }: Props) {
  const open = mine.filter((c) => c.open).length;
  const [q, setQ] = useState("");
  const found = mine.filter((c) => finds(q, `${c.title} ${c.where} ${c.region} ${c.notes} ${c.places.map((p) => p.name).join(" ")}`));

  return (
    <div className="bucket">
      <PageHead title={t("Bucket list")}>
        <a className="button" href={urls.new}><Icon name="plus" /> {t("Add an adventure")}</a>
      </PageHead>
      <p className="lede">
        <T text="The trips you'd like to make someday, before there are any dates. See where each could fit among <a>your plans</a>, open one to friends to find out who'd join, and turn it into a trip when it firms up."
          a={<a href={urls.timeline} />} />
      </p>

      <section>
        <PageHead level={2} title={t("Yours")}>
          {mine.length > 0 && (
            <span className="muted small">
              {open === 0 ? t("Only you see these")
                : audience === 0 ? t("Nobody follows you at Location level or above yet, so the open ones are seen by no one")
                : tn("The open ones are seen by {n} person", "The open ones are seen by {n} people", audience)}
            </span>
          )}
        </PageHead>
        {tags.length > 0 && (
          <nav className="bl-groups" aria-label={t("Groups")}>
            <a className={tag ? "bl-group" : "bl-group on"} href={urls.list} aria-current={tag ? undefined : "true"}>{t("All")}</a>
            {tags.map((g) => {
              const on = g.toLowerCase() === tag.toLowerCase();
              return <a key={g} className={on ? "bl-group on" : "bl-group"} aria-current={on ? "true" : undefined} href={`${urls.list}?group=${encodeURIComponent(g)}`}>{g}</a>;
            })}
          </nav>
        )}
        {mine.length > 6 && (
          <input type="search" className="bl-search" value={q} onChange={(ev) => setQ(ev.target.value)}
            placeholder={t("Search your list…")} aria-label={t("Search your list by title, place or notes")} />
        )}
        {mine.length > 0 && found.length === 0
          ? <Empty>{t("Nothing on your list matches that.")}</Empty>
          : mine.length > 0
          ? <ul className="bl-grid">{found.map((c) => <li key={c.code}><Mine card={c} /></li>)}</ul>
          : tag ? <Empty>{t("Nothing in this group that's still to do.")}</Empty>
          : <Empty><T text="Nothing here yet. Start with the one you keep talking about: <a>add an adventure</a>." a={<a href={urls.new} />} /></Empty>}
      </section>

      <section>
        <PageHead level={2} title={t("From friends")} />
        {friends.length > 0
          ? <ul className="bl-grid">{friends.map((c) => <li key={c.code}><Theirs card={c} /></li>)}</ul>
          : <p className="muted"><T text="When someone you follow opens an adventure to friends, or asks you along on one, it shows up here. Find people on <a>People</a>." a={<a href={urls.people} />} /></p>}
      </section>

      {done.length > 0 && (
        <section>
          <PageHead level={2} title={t("Done")} />
          <ul className="bl-done">
            {done.map((c) => <li key={c.code}><Icon name="tick" /><a href={c.url}>{c.title}</a>{c.where && <span className="muted small"> · {c.where}</span>}</li>)}
          </ul>
        </section>
      )}

      <p className="muted small bl-foot">
        <T text="Not sure where yet? <a>Where next</a> suggests places that are at their best in an open stretch." a={<a href={urls.ideas} />} />
      </p>
    </div>
  );
}
