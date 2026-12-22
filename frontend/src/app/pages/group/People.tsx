/* Who is on a group trip. The organiser invites, changes roles, removes and
   hands over from here; everyone can leave, or block someone. */
import { Field, FormErrors, type DjangoForm } from "@/components/Form";
import { Avatar, type Member } from "@/components/GroupBits";
import { Back, plural } from "@/components/bits";
import { useState } from "react";
import { Form, PostButton } from "@/lib/router";
import "../../../styles/group.css";

interface Props {
  trip: { code: string; title: string };
  me: { member: number; role: Member["role"]; can_manage: boolean; owner: boolean };
  members: Member[];
  pending: { id: number; name: string; role_label: string; by_email: boolean; link: string | null }[] | null;
  pending_count: number;
  room: number;
  max: number;
  form: DjangoForm | null;
  urls: { trip: string; me: string; self: string };
}

function CopyLink({ link }: { link: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* no clipboard: the field is selected on click instead */ }
  };
  return (
    <p className="copy-row">
      <input type="text" readOnly value={link} className="copy-field" aria-label="Invitation link" onFocus={(e) => e.currentTarget.select()} />
      <button type="button" className="button secondary small" onClick={copy}>{copied ? "Copied" : "Copy link"}</button>
    </p>
  );
}

export default function People({ trip, me, members, pending, pending_count, room, max, form, urls }: Props) {
  const next = { next: urls.self };
  const others = members.filter((m) => !m.you);
  return (
    <div className="narrow group-trip">
      <Back href={urls.trip}>{trip.title}</Back>
      <h1>People on this trip</h1>
      <ul className="g-members card">
        {members.map((m) => (
          <li key={m.id}>
            <Avatar who={m} />
            <div className="g-member-main">
              <div><b>{m.name}</b>{m.you && <span className="muted"> (you)</span>} <span className="muted small">@{m.handle}</span></div>
              <div className="small muted">{m.role_label}{m.part && ` · ${m.part}`}{m.blocked && " · blocked by you"}</div>
            </div>
            {!m.you && (
              <details className="g-menu">
                <summary aria-label={`More about ${m.name}`}><span aria-hidden="true">···</span></summary>
                <div className="g-menu-list">
                  {me.can_manage && m.role !== "organiser" && (
                    <>
                      <PostButton to={urls.trip} data={{ do: "member_role", id: m.id, role: m.role === "viewer" ? "member" : "viewer" }}>
                        Make {m.role === "viewer" ? "a member" : "view-only"}
                      </PostButton>
                      <PostButton to={urls.trip} data={{ do: "hand_over", id: m.id }}
                        confirm={`Hand “${trip.title}” over to ${m.name}? They become the organiser and the trip becomes theirs. You stay on as a member. Your own stays, expenses, notes and unshared bookings leave the trip and stay in your account.`}>
                        Hand the trip over
                      </PostButton>
                      <PostButton to={urls.trip} data={{ do: "member_remove", id: m.id }} className="danger"
                        confirm={`Remove ${m.name}? They lose access at once. Their own bookings and stays go with them.`}>
                        Remove from the trip
                      </PostButton>
                    </>
                  )}
                  <PostButton to={urls.trip} data={{ do: "block", id: m.id, on: m.blocked ? 0 : 1, ...next }}
                    confirm={m.blocked ? undefined : `Block ${m.name}? You won't see what they write on any trip, and they can't invite you. They aren't told.`}>
                    {m.blocked ? "Unblock" : "Block"}
                  </PostButton>
                </div>
              </details>
            )}
          </li>
        ))}
      </ul>

      {pending && pending.length > 0 && (
        <>
          <h2>Invited, not joined yet</h2>
          <ul className="g-members card">
            {pending.map((p) => (
              <li key={p.id}>
                <Avatar who={{ name: p.name, colour: "#94a3b8" }} />
                <div className="g-member-main">
                  <div><b>{p.name}</b></div>
                  <div className="small muted">{p.role_label}{p.by_email && " · by email link"}. They see nothing until they accept.</div>
                  {p.link && <CopyLink link={p.link} />}
                </div>
                <PostButton to={urls.trip} data={{ do: "member_cancel", id: p.id }} className="link muted">Cancel</PostButton>
              </li>
            ))}
          </ul>
        </>
      )}
      {!pending && pending_count > 0 && <p className="muted small">{plural(pending_count, "more person", "more people")} invited.</p>}

      {form && (
        <>
          <h2>Invite someone</h2>
          {room > 0 ? (
            <Form className="card form">
              <FormErrors form={form} />
              <Field field={form.fields.who} />
              <Field field={form.fields.email} />
              <Field field={form.fields.role} />
              <div className="form-actions"><button type="submit" className="button">Send invitation</button></div>
              <p className="muted small">Joining is free. Up to {max} people, invitations included. They see the route, tasks, ideas, the feed and shared bookings, nothing else of yours.</p>
              <p className="small">
                Not sure of their address, or they're not on here yet?{" "}
                <PostButton to={urls.trip} data={{ do: "member_link" }} className="link">Make a link to send yourself</PostButton>.
                Anyone you give it to can make a free account and join. Each link works once.
              </p>
            </Form>
          ) : <p className="empty">This trip is full: {max} people at most, invitations included.</p>}
        </>
      )}

      <h2>You</h2>
      <div className="card g-you">
        <p><a href={urls.me}>Your part of the trip</a>: which days you join, your budget, and emails.</p>
        {me.owner ? (
          <>
            <p className="muted small">You organise this trip. To leave it, hand it over to someone first{others.length === 0 && " (nobody else has joined yet)"}, or end the group trip.</p>
            <PostButton to={urls.trip} data={{ do: "stop_sharing" }} className="button secondary small"
              confirm={`Make “${trip.title}” private again? Everyone else loses access at once. What was written is kept and comes back if you share it again.`}>
              End the group trip
            </PostButton>
          </>
        ) : (
          <PostButton to={urls.trip} data={{ do: "leave" }} className="button secondary small"
            confirm={`Leave “${trip.title}”? Your own bookings and stays go with you; what you wrote in the feed stays.`}>
            Leave this trip
          </PostButton>
        )}
      </div>
    </div>
  );
}
