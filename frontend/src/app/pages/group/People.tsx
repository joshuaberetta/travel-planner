/* Who is on a group trip. The organiser invites, changes roles, removes and
   hands over from here; everyone can leave, or block someone. */
import { Field, FormErrors, type DjangoForm } from "@/components/Form";
import { Avatar, type Member } from "@/components/GroupBits";
import { BlockButton, More } from "@/components/BlockButton";
import { Back } from "@/components/bits";
import { type ReactNode, useState } from "react";
import { Form, PostButton } from "@/lib/router";
import "../../../styles/group.css";
import { t, T, tn } from "../../../i18n";

interface Props {
  trip: { code: string; title: string; pot?: boolean; debts?: string[] };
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
      <input type="text" readOnly value={link} className="copy-field" aria-label={t("Invitation link")} onFocus={(e) => e.currentTarget.select()} />
      <button type="button" className="button secondary small" onClick={copy}>{copied ? t("Copied") : t("Copy link")}</button>
    </p>
  );
}

/** The trip or pot becomes someone else's. */
function HandOver({ to, trip, who, className, children }: { to: string; trip: Props["trip"]; who: Member; className?: string; children?: ReactNode }) {
  const label = trip.pot ? t("Hand over the pot") : t("Hand over the trip");
  return (
    <PostButton to={to} data={{ do: "hand_over", id: who.id }} className={className}
      danger act={label} confirm={trip.pot
        ? t("Hand “{title}” over to {name}? They run the pot from then on. You stay in it as a member, and its costs stay as they are.", { title: trip.title, name: who.name })
        : t("Hand “{title}” over to {name}? They become the organiser and the trip becomes theirs. You stay on as a member. Your own stays, expenses, notes and unshared bookings leave the trip and stay in your account.", { title: trip.title, name: who.name })}>
      {children ?? label}
    </PostButton>
  );
}

export default function People({ trip, me, members, pending, pending_count, room, max, form, urls }: Props) {
  const next = { next: urls.self };
  const others = members.filter((m) => !m.you);
  const along = others.filter((m) => m.role === "co_organiser");
  return (
    <div className="narrow group-trip">
      <Back href={urls.trip}>{trip.title}</Back>
      <h1>{trip.pot ? t("People in this pot") : t("People on this trip")}</h1>
      <ul className="g-members card">
        {members.map((m) => (
          <li key={m.id}>
            <Avatar who={m} />
            <div className="g-member-main">
              <div><b>{m.name}</b>{m.you && <span className="muted">{" "}{t("(you)")}</span>} <span className="muted small">@{m.handle}</span></div>
              <div className="small muted">{m.role_label}{m.part && ` · ${m.part}`}{m.blocked && ` · ${t("blocked by you")}`}</div>
            </div>
            {!m.you && (
              <More label={t("More about {name}", { name: m.name })}>
                  {me.can_manage && m.role !== "organiser" && (me.owner || m.role !== "co_organiser") && (
                    <>
                      {m.role === "co_organiser"
                        ? <PostButton to={urls.trip} data={{ do: "member_role", id: m.id, role: "member" }}>{t("Make a member again")}</PostButton>
                        : (
                          <PostButton to={urls.trip} data={{ do: "member_role", id: m.id, role: m.role === "viewer" ? "member" : "viewer" }}>
                            {m.role === "viewer" ? t("Make a member") : t("Make view-only")}
                          </PostButton>
                        )}
                      {me.owner && m.role !== "co_organiser" && (
                        <PostButton to={urls.trip} data={{ do: "member_role", id: m.id, role: "co_organiser" }}
                          confirm={trip.pot
                            ? t("Make {name} a co-organiser of “{title}”? They can then invite and remove people too. Ending the pot and handing it over stay with you.", { title: trip.title, name: m.name })
                            : t("Make {name} a co-organiser of “{title}”? They can then change any stop or task, drop any idea, and invite and remove people. Ending the trip and handing it over stay with you. Your private plans stay private.", { title: trip.title, name: m.name })}>
                          {t("Make a co-organiser")}
                        </PostButton>
                      )}
                      {me.owner && <HandOver to={urls.trip} trip={trip} who={m} />}
                      <PostButton to={urls.trip} data={{ do: "member_remove", id: m.id }} className="danger"
                        confirm={trip.pot
                          ? t("Remove {name}? They lose access at once. The costs they added and their share of the others stay in the pot.", { name: m.name })
                          : t("Remove {name}? They lose access at once. Their own bookings and stays go with them.", { name: m.name })}>
                        {trip.pot ? t("Remove from the pot") : t("Remove from the trip")}
                      </PostButton>
                    </>
                  )}
                  {m.blocked
                    ? <PostButton to={urls.trip} data={{ do: "block", id: m.id, on: 0, ...next }}>{t("Unblock")}</PostButton>
                    : <BlockButton to={urls.trip} data={{ do: "block", id: m.id, on: 1, ...next }} name={m.name} together={trip.pot ? "pot" : "trip"} />}
              </More>
            )}
          </li>
        ))}
      </ul>

      {pending && pending.length > 0 && (
        <>
          <h2>{t("Invited, not joined yet")}</h2>
          <ul className="g-members card">
            {pending.map((p) => (
              <li key={p.id}>
                <Avatar who={{ name: p.name, colour: "#b9b09b" }} />
                <div className="g-member-main">
                  <div><b>{p.name}</b></div>
                  <div className="small muted">{p.role_label}{p.by_email && ` · ${t("by email link")}`}. {t("They see nothing until they accept.")}</div>
                  {p.link && <CopyLink link={p.link} />}
                </div>
                <PostButton to={urls.trip} data={{ do: "member_cancel", id: p.id }} className="link muted">{t("Cancel")}</PostButton>
              </li>
            ))}
          </ul>
        </>
      )}
      {!pending && pending_count > 0 && <p className="muted small">{tn("{n} more person invited.", "{n} more people invited.", pending_count)}</p>}

      {form && (
        <>
          <h2>{t("Invite someone")}</h2>
          {room > 0 ? (
            <Form className="card form">
              <FormErrors form={form} />
              <Field field={form.fields.who} />
              <Field field={form.fields.email} />
              <Field field={form.fields.role} />
              <div className="form-actions"><button type="submit" className="button">{t("Send invitation")}</button></div>
              <p className="muted small">{trip.pot
                ? <T text="Joining is free. Up to {max} people, invitations included. They see the pot's costs, who paid and who owes whom, nothing else of yours." max={max} />
                : <T text="Joining is free. Up to {max} people, invitations included. They see the route, tasks, ideas, the feed and shared bookings, nothing else of yours." max={max} />}</p>
              <p className="small">
                <T text="Not sure of their address, or they're not on here yet? <button>Make a link to send yourself</button>. Anyone you give it to can make a free account and join. Each link works once."
                  button={<PostButton to={urls.trip} data={{ do: "member_link" }} className="link">{null}</PostButton>} />
              </p>
            </Form>
          ) : <p className="empty">{trip.pot
            ? <T text="This pot is full: {max} people at most, invitations included." max={max} />
            : <T text="This trip is full: {max} people at most, invitations included." max={max} />}</p>}
        </>
      )}

      <h2>{t("You")}</h2>
      <div className="card g-you">
        <p>{trip.pot
          ? <T text="<a>Your own settings for this pot</a>." a={<a href={urls.me} />} />
          : <T text="<a>Your part of the trip</a>: which days you join, your budget, and emails." a={<a href={urls.me} />} />}</p>
        {me.owner ? (
          <>
            <p className="muted small">{trip.pot
              ? t("You started this pot. To leave it, hand it over to someone first, or end it for everyone.")
              : others.length === 0
                ? t("You organise this trip. To leave it, hand it over to someone first (nobody else has joined yet), or end the group trip.")
                : t("You organise this trip. To leave it, hand it over to someone first, or end the group trip.")}</p>
            {trip.pot && (trip.debts?.length ?? 0) > 0 && (
              <p className="small"><b>{t("Still owed:")}</b> {trip.debts!.join("; ")}. {t("Settle that before ending the pot, or note it.")}</p>
            )}
            {along.length > 0 && (
              <p className="small"><b>{t("Hand over to a co-organiser:")}</b>{" "}
                {along.map((m, n) => <span key={m.id}>{n > 0 && " · "}<HandOver to={urls.trip} trip={trip} who={m} className="link">{m.name}</HandOver></span>)}</p>
            )}
            <PostButton to={urls.trip} data={{ do: "stop_sharing" }} className="button secondary small"
              danger confirm={trip.pot
                ? (trip.debts?.length
                  ? t("End “{title}” for everyone? Still owed: {debts}. Settle that first, or note it: the balance is not shown after the pot ends. The others lose access at once.", { title: trip.title, debts: trip.debts.join("; ") })
                  : t("End “{title}” for everyone? Nobody owes anything. The others lose access at once. Its costs are kept and come back if you share it again.", { title: trip.title }))
                : t("Make “{title}” private again? Everyone else loses access at once. What was written is kept and comes back if you share it again.", { title: trip.title })}>
              {trip.pot ? t("End the pot") : t("End the group trip")}
            </PostButton>
          </>
        ) : (
          <PostButton to={urls.trip} data={{ do: "leave" }} className="button secondary small"
            danger confirm={trip.pot
              ? t("Leave “{title}”? The costs you added and your share of the others stay in the pot.", { title: trip.title })
              : t("Leave “{title}”? Your own bookings and stays go with you; what you wrote in the feed stays.", { title: trip.title })}>
            {trip.pot ? t("Leave this pot") : t("Leave this trip")}
          </PostButton>
        )}
      </div>
    </div>
  );
}
