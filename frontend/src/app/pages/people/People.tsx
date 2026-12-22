/* People: who follows you and how much they see, who you follow, contacts you
   keep plans for yourself, and your private notes on where people are based. */
import { Fragment } from "react";
import { Dot, type PersonRef, plural } from "@/components/bits";
import { Form, PostButton, visit } from "@/lib/router";

interface FollowRow {
  id: number; person: PersonRef; username: string; level: string; level_name: string; known_url: string;
  remove_url: string; approve_url: string; level_url: string; follow_back_url: string | null;
}
interface Contact extends PersonRef { stays: number; add_stay_url: string; edit_url: string; known_url: string; delete_url: string }
interface Props {
  requests: FollowRow[]; followers: FollowRow[]; following: FollowRow[];
  pending: { id: number; name: string; url: string }[];
  invites: { id: number; email: string; sent: string; url: string }[];
  invites_enabled: boolean;
  levels: [string, string][];
  contacts: Contact[];
  known: { country: string; people: { name: string; where: string; url: string }[] }[];
  urls: { follow: string; add_contact: string; sharing: string; profile: string };
}

function Levels({ levels, value, onChange }: { levels: [string, string][]; value: string; onChange?: (v: string) => void }) {
  return (
    <select name="level" aria-label="What they see" defaultValue={value} onChange={onChange && ((ev) => onChange(ev.target.value))}>
      {levels.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
    </select>
  );
}

export default function People({ requests, followers, following, pending, invites, invites_enabled, levels, contacts, known, urls }: Props) {
  return (
    <>
      <h1>People</h1>

      {requests.length > 0 && (
        <section className="card highlight">
          <h2>Requests to follow you</h2>
          <p className="muted small">Choose how much each person sees of the stays you mark for followers. Approving does not let you see their plans.</p>
          <ul className="people">
            {requests.map((f) => (
              <li key={f.id}>
                <span><Dot colour={f.person.colour} /><strong>{f.person.name}</strong> <span className="muted small">@{f.username}</span></span>
                <Form action={f.approve_url} className="inline-form" keepScroll>
                  <Levels levels={levels} value="location" />
                  <button type="submit" className="button small">Approve</button>
                </Form>
                <PostButton to={f.remove_url} className="link danger">Decline</PostButton>
                {f.follow_back_url && <PostButton to={f.follow_back_url} className="button secondary small">Ask to follow them too</PostButton>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="card">
        <h2>Follow someone</h2>
        <Form action={urls.follow} className="inline-form" key={pending.length + invites.length}>
          <input type="text" name="who" maxLength={254} required aria-label="Username or email"
            placeholder="e.g. shantara or name@example.com" autoCapitalize="none" autoCorrect="off" />
          <button type="submit" className="button">Send request</button>
        </Form>
        <p className="muted small">
          They'll get an email and choose what you see.
          {invites_enabled && " Not on here yet? Enter their email address and they'll get an invite to join."}
        </p>
        {pending.length > 0 && (
          <p className="small">Waiting for:{" "}
            {pending.map((f, i) => (
              <Fragment key={f.id}>{i > 0 && ", "}{f.name} <PostButton to={f.url} className="link small">cancel</PostButton></Fragment>
            ))}
          </p>
        )}
        {invites.length > 0 && (
          <p className="small">Invited:{" "}
            {invites.map((v, i) => (
              <Fragment key={v.id}>{i > 0 && ", "}{v.email} <span className="muted">({v.sent})</span> <PostButton to={v.url} className="link small">cancel</PostButton></Fragment>
            ))}
          </p>
        )}
      </section>

      <div className="two-col">
        <section className="card">
          <h2>You follow</h2>
          {following.length ? (
            <ul className="people">
              {following.map((f) => (
                <li key={f.id}>
                  <span><Dot colour={f.person.colour} /><strong>{f.person.name}</strong></span>
                  <span className="muted small">shows you: {f.level_name}</span>
                  <a className="small" href={f.known_url}>where they're based</a>
                  <PostButton to={f.remove_url} confirm={`Unfollow ${f.person.name}?`} className="link danger">Unfollow</PostButton>
                </li>
              ))}
            </ul>
          ) : <p className="muted">Nobody yet.</p>}
        </section>
        <section className="card">
          <div className="card-head"><h2>Following you</h2><a className="small" href={urls.sharing}>Groups and preview</a></div>
          {followers.length ? (
            <ul className="people">
              {followers.map((f) => (
                <li key={f.id}>
                  <span><Dot colour={f.person.colour} /><strong>{f.person.name}</strong></span>
                  <span className="inline-form" key={f.level}>
                    <Levels levels={levels} value={f.level}
                      onChange={(level) => void visit(f.level_url, { method: "post", data: { level }, keepScroll: true })} />
                  </span>
                  {f.follow_back_url && <PostButton to={f.follow_back_url} className="button secondary small">Follow back</PostButton>}
                  <PostButton to={f.remove_url} className="link danger"
                    confirm={`Remove ${f.person.name}? They will no longer see your plans.`}>Remove</PostButton>
                </li>
              ))}
            </ul>
          ) : <p className="muted">Nobody yet.</p>}
        </section>
      </div>

      <section className="card">
        <div className="card-head">
          <h2>Contacts</h2>
          <a className="button small" href={urls.add_contact}>+ Add contact</a>
        </div>
        <p className="muted small">People without an account whose plans you keep yourself, such as a partner who isn't on here yet. Only you see them.</p>
        {contacts.length ? (
          <ul className="people">
            {contacts.map((c) => (
              <li key={c.id}>
                <span><Dot colour={c.colour} /><strong>{c.name}</strong></span>
                <span className="muted small">{plural(c.stays, "stay")}</span>
                <a className="small" href={c.add_stay_url}>+ Stay</a>
                <a className="small" href={c.edit_url}>Edit</a>
                <a className="small" href={c.known_url}>Where they're based</a>
                <a className="small danger" href={c.delete_url}>Delete</a>
              </li>
            ))}
          </ul>
        ) : <p className="muted">None yet.</p>}
      </section>

      <section className="card">
        <h2>People I know, by place</h2>
        <p className="muted small">
          Private: where friends and colleagues are based, so you get a reminder to reach out before a trip near them
          (set how early on your <a href={urls.profile}>profile</a>). Add places from a contact or someone you follow. Only you see this.
        </p>
        {known.length ? known.map((c) => (
          <p key={c.country}><strong>{c.country}</strong>:{" "}
            {c.people.map((p, i) => (
              <Fragment key={p.url + p.where}>{i > 0 && ", "}<a href={p.url}>{p.name}</a> <span className="muted small">({p.where})</span></Fragment>
            ))}
          </p>
        )) : <p className="muted">Nobody yet.</p>}
      </section>

      <p className="muted small">Followers only see stays you mark “People I let follow me”. Notes are never shared.</p>
    </>
  );
}
