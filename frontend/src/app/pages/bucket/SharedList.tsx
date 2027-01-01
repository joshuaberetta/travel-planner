/* One shared list of adventures: its ideas with votes and comments, the
   people on it, and the ways to add an idea or make one a group trip. */
import { useState } from "react";
import { Avatar, length, Months, sizeName, type Who } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { Back, Empty, Out, PageHead } from "@/components/bits";
import { LinkShare } from "@/components/LinkShare";
import { Form, PostButton } from "@/lib/router";
import { monthName, t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Comment { id: number; by: Who; text: string; can_remove: boolean }
interface Idea {
  id: number; title: string; where: string; months: number[]; days: number | null; days_max: number | null; size: string;
  link: string; note: string; by: Who; mine: boolean; can_remove: boolean; votes: number; voted: boolean; voters: string[];
  comments: Comment[]; became_trip: boolean; trip: { title: string; url: string } | null; askable: Who[];
}
interface Person extends Who { id: number; status: "owner" | "in" | "invited" }
interface Props {
  list: { code: string; name: string; note: string; own: boolean; owner: Who; link: string };
  people: Person[];
  invitable: Who[];
  ideas: Idea[];
  addable: { code: string; title: string }[];
  sizes: { key: string; name: string }[];
  group_trips: boolean;
  urls: { back: string; people: string; pricing: string };
}

function Plan({ idea, can, pricing }: { idea: Idea; can: boolean; pricing: string }) {
  if (idea.became_trip) {
    return idea.trip
      ? <p className="sl-trip"><Icon name="check" /><a href={idea.trip.url}>{t("It's a group trip now: {title}", { title: idea.trip.title })}</a></p>
      : <p className="sl-trip muted"><Icon name="check" />{t("Someone made this a group trip. You see it once they invite you.")}</p>;
  }
  return (
    <details className="sl-plan">
      <summary>{t("Make this a group trip")}</summary>
      {!can
        ? <p className="muted small">{t("Starting a group trip is part of Plus.")} <a href={pricing}>{t("See the plans")}</a></p>
        : (
          <Form className="sl-form">
            <input type="hidden" name="do" value="plan" />
            <input type="hidden" name="idea" value={idea.id} />
            <p className="muted small">{t("You become the organiser. Dates, route and costs are then planned on the trip, as for any group trip.")}</p>
            {idea.askable.length > 0
              ? (
                <fieldset className="sl-ask">
                  <legend>{t("Invite from this list")}</legend>
                  {idea.askable.map((p) => <label key={p.username}><input type="checkbox" name="username" value={p.username} defaultChecked={idea.voters.includes(p.name)} /> {p.name}</label>)}
                  <p className="muted small">{t("Each gets an email invitation in your name.")}</p>
                </fieldset>
              )
              : <p className="muted small">{t("You can invite people on the trip's own page: only people you follow, or who follow you, can be asked.")}</p>}
            <button type="submit" className="button small">{t("Make the group trip")}</button>
          </Form>
        )}
    </details>
  );
}

function IdeaCard({ idea, can, pricing }: { idea: Idea; can: boolean; pricing: string }) {
  const long = length({ days: idea.days, days_max: idea.days_max, year: null });
  return (
    <li className="card sl-idea">
      <div className="sl-top">
        <h3>{idea.title}</h3>
        <PostButton to="" data={{ do: idea.voted ? "unvote" : "vote", idea: idea.id }} className={idea.voted ? "button small sl-vote on" : "button secondary small sl-vote"}
          aria-pressed={idea.voted} title={idea.voters.join(", ")}>
          <Icon name="star" />{tn("{n} vote", "{n} votes", idea.votes)}
        </PostButton>
      </div>
      <p className="bl-meta">
        {idea.where && <span><Icon name="pin" />{idea.where}</span>}
        {long && <span>{long}</span>}
        {idea.size && <span className="bl-tag ready">{sizeName(idea.size)}</span>}
      </p>
      <Months months={idea.months} />
      {idea.note && <p>{idea.note}</p>}
      {idea.link && <p className="small"><Out href={idea.link}>{t("Open the link")}</Out></p>}
      <p className="bl-by muted small"><Avatar who={idea.by} />{idea.mine ? t("You added this") : t("Added by {name}", { name: idea.by.name })}
        {idea.can_remove && <PostButton to="" data={{ do: "remove_idea", idea: idea.id }} className="link danger" confirm={t("Take “{title}” off the list? Its votes and comments go with it.", { title: idea.title })}>{t("Remove")}</PostButton>}
      </p>
      {idea.comments.length > 0 && (
        <ul className="sl-comments">
          {idea.comments.map((c) => (
            <li key={c.id}><strong>{c.by.name}</strong> {c.text}
              {c.can_remove && <PostButton to="" data={{ do: "remove_comment", idea: idea.id, comment: c.id }} className="link muted small" act={t("Delete")} aria-label={t("Delete this comment")}><Icon name="close" /></PostButton>}
            </li>
          ))}
        </ul>
      )}
      <Form className="bl-addtag" clear>
        <input type="hidden" name="do" value="comment" />
        <input type="hidden" name="idea" value={idea.id} />
        <input name="text" maxLength={300} required placeholder={t("Add a comment")} aria-label={t("Comment on {title}", { title: idea.title })} />
        <button type="submit" className="button secondary small">{t("Send")}</button>
      </Form>
      <Plan idea={idea} can={can} pricing={pricing} />
    </li>
  );
}

function Add({ addable, sizes }: Pick<Props, "addable" | "sizes">) {
  const [own, setOwn] = useState(false);
  return (
    <section className="card sl-new">
      <h2>{t("Add an idea")}</h2>
      {addable.length > 0 && (
        <p className="sl-switch">
          <button type="button" className={own ? "chip" : "chip on"} aria-pressed={!own} onClick={() => setOwn(false)}>{t("A new idea")}</button>
          <button type="button" className={own ? "chip on" : "chip"} aria-pressed={own} onClick={() => setOwn(true)}>{t("One of my adventures")}</button>
        </p>
      )}
      {own ? (
        <Form className="sl-form" clear>
          <input type="hidden" name="do" value="add_mine" />
          <label>{t("Which one")}<select name="adventure" required>{addable.map((a) => <option key={a.code} value={a.code}>{a.title}</option>)}</select></label>
          <label>{t("A note for the list (optional)")}<input name="note" maxLength={300} /></label>
          <p className="muted small">{t("The list gets a copy of its title, where, months, length, link and whether it is a micro or grand adventure. Your notes, tags, research and who would join stay with you, and later changes to your adventure don't reach the list.")}</p>
          <button type="submit" className="button">{t("Add to the list")}</button>
        </Form>
      ) : (
        <Form className="sl-form" clear>
          <input type="hidden" name="do" value="add" />
          <label>{t("What")}<input name="title" maxLength={200} required placeholder={t("Sleep out on the ridge above the lake")} /></label>
          <label>{t("Where (optional)")}<input name="where" maxLength={200} /></label>
          <fieldset className="sl-months">
            <legend>{t("Best months (optional)")}</legend>
            {Array.from({ length: 12 }, (_, i) => <label key={i}><input type="checkbox" name="months" value={i + 1} /> {monthName(i, "short")}</label>)}
          </fieldset>
          <div className="sl-pair">
            <label>{t("About how many days (optional)")}<input name="days" type="number" min={1} max={3650} inputMode="numeric" /></label>
            <label>{t("Micro or grand")}<select name="size" defaultValue=""><option value="">{t("Neither")}</option>{sizes.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}</select></label>
          </div>
          <label>{t("Link (optional)")}<input name="link" type="url" maxLength={200} placeholder="https://" /></label>
          <label>{t("A note for the list (optional)")}<input name="note" maxLength={300} /></label>
          <button type="submit" className="button">{t("Add to the list")}</button>
        </Form>
      )}
    </section>
  );
}

function People({ list, people, invitable, urls }: Pick<Props, "list" | "people" | "invitable" | "urls">) {
  return (
    <section className="card sl-new">
      <h2>{t("On this list")}</h2>
      <ul className="sl-people">
        {people.map((p) => (
          <li key={p.username}><Avatar who={p} /><span>{p.name}</span>
            <span className="muted small">{p.status === "owner" ? t("keeps the list") : p.status === "invited" ? t("asked, no answer yet") : ""}</span>
            {list.own && p.status !== "owner" && <PostButton to="" data={{ do: "remove_person", person: p.id }} className="link danger small"
              confirm={p.status === "invited" ? t("Take back the invitation to {name}?", { name: p.name }) : t("Take {name} off the list? Their ideas, votes and comments go with them, and the invite link won't bring them back. You can ask them again by name.", { name: p.name })}>{t("Remove")}</PostButton>}
          </li>
        ))}
      </ul>
      {list.own ? (
        <>
          {invitable.length > 0
            ? (
              <Form className="bl-inline">
                <input type="hidden" name="do" value="invite" />
                <label>{t("Ask someone onto it")}<select name="username" required>{invitable.map((p) => <option key={p.username} value={p.username}>{p.name}</option>)}</select></label>
                <button type="submit" className="button secondary">{t("Ask")}</button>
              </Form>
            )
            : <p className="muted small">{t("You can ask people you follow, or who follow you.")} <a href={urls.people}>{t("People")}</a></p>}
          <p className="muted small">{t("They get an email with the list's name, and see the list once they say yes.")}</p>
          <div className="bl-link">
            {list.link
              ? (
                <>
                  <LinkShare label={t("Invite link")} url={list.link} title={list.name} text={t("Join my list on Vagemo: {name}", { name: list.name })}>
                    <PostButton to="" data={{ do: "unlink" }} className="link muted">{t("Turn the link off")}</PostButton>
                  </LinkShare>
                  <p className="muted small">{t("Anyone with the link can see the list's name and join it; someone new to Vagemo makes a free account first. You get an email when someone joins. Turn it off and it stops working.")}</p>
                </>
              )
              : (
                <>
                  <PostButton to="" data={{ do: "link" }} className="button secondary"><Icon name="share" />{t("Invite with a link")}</PostButton>
                  <p className="muted small">{t("For WhatsApp or any chat. Whoever opens it sees the list's name and can join; someone new to Vagemo makes a free account first.")}</p>
                </>
              )}
          </div>
          <details className="sl-plan">
            <summary>{t("Rename or delete the list")}</summary>
            <Form className="sl-form">
              <input type="hidden" name="do" value="rename" />
              <label>{t("Name")}<input name="name" maxLength={80} required defaultValue={list.name} /></label>
              <label>{t("What it's for (optional)")}<input name="note" maxLength={300} defaultValue={list.note} /></label>
              <button type="submit" className="button secondary small">{t("Save")}</button>
            </Form>
            <PostButton to="" data={{ do: "delete" }} className="link danger" confirm={t("Delete “{name}” for everyone on it? Its ideas, votes and comments go too. Group trips made from it stay.", { name: list.name })}>{t("Delete the list")}</PostButton>
          </details>
        </>
      ) : (
        <PostButton to="" data={{ do: "leave" }} className="link danger" confirm={t("Leave “{name}”? The ideas you added, your votes and your comments go with you.", { name: list.name })}>{t("Leave the list")}</PostButton>
      )}
    </section>
  );
}

export default function SharedList({ list, people, invitable, ideas, addable, sizes, group_trips, urls }: Props) {
  const sorted = [...ideas].sort((a, b) => b.votes - a.votes);
  return (
    <div className="narrow bucket">
      <Back href={urls.back}>{t("Shared lists")}</Back>
      <PageHead title={list.name} />
      {list.note && <p className="lede">{list.note}</p>}
      {sorted.length === 0
        ? <Empty>{t("Nothing on the list yet. Add the first idea below.")}</Empty>
        : <ul className="bl-taglist">{sorted.map((i) => <IdeaCard key={i.id} idea={i} can={group_trips} pricing={urls.pricing} />)}</ul>}
      <Add addable={addable} sizes={sizes} />
      <People list={list} people={people} invitable={invitable} urls={urls} />
    </div>
  );
}
