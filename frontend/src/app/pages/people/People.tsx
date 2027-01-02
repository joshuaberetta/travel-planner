/* People, in the order someone new needs them: requests waiting, the two things
   to do here (show your plans, see someone's), then who you follow and who
   follows you, contacts you keep plans for yourself, and your private notes on
   where people are based. A section with nobody in it isn't shown. */
import { Fragment, useState } from "react";
import { BlockButton, More } from "@/components/BlockButton";
import { Dot, type PersonRef } from "@/components/bits";
import { Icon } from "@/components/Icon";
import { byName, useSome } from "@/components/some";
import { LinkShare } from "@/components/LinkShare";
import { Form, PostButton, visit } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

interface FollowRow {
  id: number; person: PersonRef; username: string; level: string; level_name: string; url: string; known_url: string;
  remove_url: string; approve_url: string; level_url: string; follow_back_url: string | null;
  block_url: string; together: boolean;
}
interface Contact extends PersonRef { url: string; stays: number; based: string; linked: string; add_stay_url: string; edit_url: string; known_url: string; delete_url: string }
interface Props {
  requests: FollowRow[]; followers: FollowRow[]; following: FollowRow[];
  pending: { id: string; name: string; url: string }[];
  invites: { id: number; email: string; sent: string; url: string }[];
  invites_enabled: boolean; link: string; only_me?: number;
  levels: [string, string][];
  contacts: Contact[];
  blocked?: { id: number; name: string; username: string; url: string }[];
  known: { country: string; people: { name: string; where: string; dates: string; url: string }[] }[];
  urls: { follow: string; link: string; add_contact: string; sharing: string; profile: string; plans: string; share_stays: string };
}

function Block({ f }: { f: FollowRow }) {
  return <More label={t("More about {name}", { name: f.person.name })}><BlockButton to={f.block_url} name={f.person.name} together={f.together ? "trips" : ""} /></More>;
}

function Levels({ levels, value, onChange }: { levels: [string, string][]; value: string; onChange?: (v: string) => void }) {
  return (
    <select name="level" aria-label={t("What they see")} defaultValue={value} onChange={onChange && ((ev) => onChange(ev.target.value))}>
      {levels.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
    </select>
  );
}

type Choice = "show" | "see";
const CHOICES = (): [Choice, string, string][] => [
  ["show", t("Let someone see my plans"), t("Send them your link. You approve each person and choose what they see.")],
  ["see", t("See someone else's plans"), t("Ask to follow them, or keep the plans of someone who isn't on here.")],
];

export default function People({ requests, followers, following, pending, invites, invites_enabled, link, levels, contacts, known, urls, only_me = 0, blocked = [] }: Props) {
  const mine = useSome(byName(contacts), (c) => `${c.name} ${c.based}`);
  const theirs = useSome(byName(following), (f) => `${f.person.name} ${f.username}`);
  const ours = useSome(byName(followers), (f) => `${f.person.name} ${f.username}`);
  const places = useSome(known, (c) => `${c.country} ${c.people.map((p) => `${p.name} ${p.where}`).join(" ")}`);
  // A link can lead straight to one of the two: /people/#see
  const [open, setOpen] = useState<Choice | null>(() => (["show", "see"] as const).find((c) => location.hash === `#${c}`) ?? null);
  return (
    <>
      <h1>{t("People")}</h1>
      {(followers.length > 0 || following.length > 0) && <p className="small"><T text="Plan together with someone? <a>Travel partners</a> edit chosen stays and trips with each other." a={<a href="/partners/" />} /></p>}

      {requests.length > 0 && (
        <section className="card highlight">
          <h2>{t("Requests to follow you")}</h2>
          <p className="muted small">{t("Choose how much each person sees of the stays you mark for followers. Approving does not let you see their plans.")}</p>
          <ul className="people">
            {requests.map((f) => (
              <li key={f.id}>
                <span><Dot colour={f.person.colour} /><strong>{f.person.name}</strong> <span className="muted small">@{f.username}</span></span>
                <Form action={f.approve_url} className="inline-form" keepScroll>
                  <Levels levels={levels} value="location" />
                  <button type="submit" className="button small">{t("Approve")}</button>
                </Form>
                <PostButton to={f.remove_url} className="link danger">{t("Decline")}</PostButton>
                {f.follow_back_url && <PostButton to={f.follow_back_url} className="button secondary small">{t("Ask to follow them too")}</PostButton>}
                <Block f={f} />
              </li>
            ))}
          </ul>
        </section>
      )}

      {only_me > 0 && (
        <div className="card notice-card">
          <p>{tn("{n} upcoming stay of yours is set to “Only me”, so nobody following you sees it.", "{n} upcoming stays of yours are set to “Only me”, so nobody following you sees them.", only_me)}</p>
          <p className="form-actions">
            <PostButton to={urls.share_stays} className="button small"
              confirm={t("Let everyone following you see these stays, each at the level you gave them?")}>{t("Let followers see them")}</PostButton>
            <a href={urls.plans}>{t("Choose one by one")}</a>
          </p>
        </div>
      )}
      <div className="choices" role="group" aria-label={t("What would you like to do?")}>
        {CHOICES().map(([key, label, about]) => (
          <button type="button" key={key} id={key} aria-expanded={open === key} aria-controls={`${key}-how`}
            onClick={() => setOpen(open === key ? null : key)}><strong>{label}</strong><span className="muted small">{about}</span></button>
        ))}
      </div>

      {open === "show" && (
      <section className="card" id="show-how">
        <h2>{t("Your follow link")}</h2>
        {link ? (
          <>
            <LinkShare label={t("Post it anywhere: a story, a bio, a chat")} url={link} title={t("Follow my travels")} text={t("Follow my travels on Vagemo:")}>
              <PostButton to={urls.link} data={{ do: "off" }} className="link muted">{t("Turn the link off")}</PostButton>
            </LinkShare>
            <p className="muted small">{t("Whoever opens it sees your name and can ask to follow you; someone new makes a free account first. Nobody sees anything until you approve them here and choose what they see.")}</p>
          </>
        ) : (
          <>
            <p className="muted">{t("One link for your story, your bio or a chat. People who open it can ask to follow you, and you approve each one.")}</p>
            <PostButton to={urls.link} data={{ do: "on" }} className="button secondary"><Icon name="share" />{t("Make my follow link")}</PostButton>
          </>
        )}
        <p className="small"><a href={urls.sharing}>{t("Groups and preview")}</a></p>
      </section>
      )}

      {open === "see" && (
      <section className="card" id="see-how">
        <h2>{t("Follow someone")}</h2>
        <Form action={urls.follow} className="inline-form" key={pending.length + invites.length}>
          <input type="text" name="who" maxLength={254} required aria-label={t("Username or email")}
            placeholder={t("e.g. their-username or name@example.com")} autoCapitalize="none" autoCorrect="off" />
          <button type="submit" className="button">{t("Send request")}</button>
        </Form>
        <p className="muted small">
          {t("They'll get an email and choose what you see.")}
          {invites_enabled && ` ${t("Not on here yet? Enter their email address and they'll get an invite to join.")}`}
        </p>
        <p className="muted small"><T text="Not on Vagemo? <a>Add them as a contact</a>, put in their dates, and overlaps work the same way." a={<a href={urls.add_contact} />} /></p>
      </section>
      )}

      {pending.length + invites.length > 0 && (
      <section className="card">
        <h2>{t("Asked")}</h2>
        {pending.length > 0 && (
          <p className="small">{t("Waiting for:")}{" "}
            {pending.map((f, i) => (
              <Fragment key={f.id}>{i > 0 && ", "}{f.name} <PostButton to={f.url} className="link small">{t("cancel")}</PostButton></Fragment>
            ))}
            <span className="muted" style={{ display: "block" }}>{t("No answer? Check the spelling: we can't tell you whether a username exists. You can cancel and try again.")}</span>
          </p>
        )}
        {invites.length > 0 && (
          <p className="small">{t("Invited:")}{" "}
            {invites.map((v, i) => (
              <Fragment key={v.id}>{i > 0 && ", "}{v.email} <span className="muted">({v.sent})</span> <PostButton to={v.url} className="link small">{t("cancel")}</PostButton></Fragment>
            ))}
          </p>
        )}
      </section>
      )}

      {(following.length > 0 || followers.length > 0) && (
      <div className={following.length && followers.length ? "two-col" : "two-col one"}>
        {following.length > 0 && (
        <section className="card">
          <h2>{t("You follow")}</h2>
          <>{theirs.search}
            <ul className="people">
              {theirs.rows.map((f) => (
                <li key={f.id} data-opens={f.url}>
                  <span><Dot colour={f.person.colour} /><strong><a href={f.url}>{f.person.name}</a></strong></span>
                  <span className="muted small"><T text="shows you: {level_name}" level_name={f.level_name} /></span>
                  <a className="small" href={f.url}>{t("where they're based")}</a>
                  <PostButton to={f.remove_url} confirm={t("Unfollow {name}?", { name: f.person.name })} className="link danger">{t("Unfollow")}</PostButton>
                  <Block f={f} />
                </li>
              ))}
            </ul>
            {theirs.more}</>
        </section>
        )}
        {followers.length > 0 && (
        <section className="card">
          <div className="card-head"><h2>{t("Following you")}</h2><a className="small" href={urls.sharing}>{t("Groups and preview")}</a></div>
          <>{ours.search}
            <ul className="people">
              {ours.rows.map((f) => (
                <li key={f.id}>
                  <span><Dot colour={f.person.colour} /><strong>{f.person.name}</strong></span>
                  <span className="inline-form" key={f.level}>
                    <Levels levels={levels} value={f.level}
                      onChange={(level) => void visit(f.level_url, { method: "post", data: { level }, keepScroll: true })} />
                  </span>
                  {f.follow_back_url && <PostButton to={f.follow_back_url} className="button secondary small">{t("Follow back")}</PostButton>}
                  <PostButton to={f.remove_url} className="link danger"
                    confirm={t("Remove {name}? They will no longer see your plans.", { name: f.person.name })}>{t("Remove")}</PostButton>
                  <Block f={f} />
                </li>
              ))}
            </ul>
            {ours.more}</>
        </section>
        )}
      </div>
      )}

      {contacts.length > 0 && (
      <section className="card">
        <div className="card-head">
          <h2>{t("Contacts")}</h2>
          <a className="button small" href={urls.add_contact}>{t("+ Add contact")}</a>
        </div>
        <p className="muted small">{t("People without an account whose plans you keep yourself, such as a partner who isn't on here yet. Only you see them.")}</p>
        <>{mine.search}
          <ul className="people">
            {mine.rows.map((c) => (
              <li key={c.id} data-opens={c.url}>
                <span><Dot colour={c.colour} /><strong><a href={c.url}>{c.name}</a></strong></span>
                <span className="muted small">{[c.based, c.stays > 0 ? tn("{n} stay", "{n} stays", c.stays) : c.based ? "" : t("no stays yet")].filter(Boolean).join(" · ")}</span>
                {c.linked && <span className="pill" title={t("Your private notes on someone who has an account. Only you see them.")}>{t("your private notes")}</span>}
                <span className="row-links">
                  <a className="small" href={c.add_stay_url}>{t("+ Stay")}</a>
                  <a className="small" href={c.edit_url}>{t("Edit")}</a>
                  <a className="small" href={c.url}>{t("Where they're based")}</a>
                  <a className="small danger" href={c.delete_url}>{t("Delete")}</a>
                </span>
              </li>
            ))}
          </ul>
          {mine.more}</>
      </section>
      )}

      {known.length > 0 && (
      <section className="card" id="by-place">
        <h2>{t("People I know, by place")}</h2>
        <p className="muted small">
          <T text="Private: where friends and colleagues are based, so you get a reminder to reach out before a trip near them (set how early on your <a>profile</a>). Add places from a contact or someone you follow. Only you see this." a={<a href={urls.profile} />} />
        </p>
        {places.search}
        {places.rows.map((c) => (
          <p key={c.country}><strong>{c.country}</strong>:{" "}
            {c.people.map((p, i) => (
              <Fragment key={p.url + p.where}>{i > 0 && ", "}<a href={p.url}>{p.name}</a> <span className="muted small">({p.where}{p.dates && `, ${p.dates}`})</span></Fragment>
            ))}
          </p>
        ))}
        {places.more}
      </section>
      )}

      {blocked.length > 0 && (
        <section className="card">
          <h2>{t("Blocked by you")}</h2>
          <p className="muted small">{t("Unblocking brings no follow back. Either of you can ask again.")}</p>
          <ul className="people">
            {blocked.map((b) => (
              <li key={b.id}>
                <span><strong>{b.name}</strong> <span className="muted small">@{b.username}</span></span>
                <PostButton to={b.url} className="link">{t("Unblock")}</PostButton>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="muted small">{t("Followers only see stays you mark “People I let follow me”, and those set to “Only the people on it” if they are on them. Notes and bookings are shown only to followers you gave Full.")} {t("If you show someone less later, what they have already read stays read, also in answers from their assistant.")}</p>
    </>
  );
}
