/* The waiting list and the businesses that want to be a partner, for the
   site's owner only, so it is in English like the rest of the back office. */
import "../../styles/whatson.css";
import type { ReactNode } from "react";
import { PostButton } from "@/lib/router";

interface Person {
  id: number; email: string; joined_list: string; confirmed: string | null; language: string; source: string;
  status: string; status_label: string; invited: string | null; link_until: string | null; link_expired: boolean;
}
interface Partner {
  id: number; business: string; kind: string; email: string; website: string; where: string; note: string;
  written: string; status: string; status_label: string; contacted: string | null; closed: string | null;
}
interface Pages { total: number; page: number; next_page: number | null }
interface Props {
  waitlist: (Pages & { people: Person[]; counts: Record<string, number> }) | null;
  partner: (Pages & { partners: Partner[] }) | null;
  q: string; status: string; stage: string; statuses: Record<string, string>; stages: Record<string, string>;
  one: boolean; invites_on: boolean; days: number; urls: { office: string; all: string };
}

const Act = ({ id, to, children, ...rest }: { id: number; to: string; children: ReactNode; confirm?: string; className?: string }) =>
  <PostButton to="" data={{ do: to, id }} className="button small secondary" {...rest}>{children}</PostButton>;

const address = (email: string) => <a href={`mailto:${encodeURIComponent(email)}`}>{email}</a>;

function More({ pages, name, at }: { pages: Pages; name: string; at: Record<string, string> }) {
  const to = (n: number) => "?" + new URLSearchParams({ ...at, [name]: String(n) }).toString();
  if (pages.page === 1 && !pages.next_page) return null;
  return (
    <p className="office-acts">
      {pages.page > 1 && <a className="button small secondary" href={to(pages.page - 1)}>Newer</a>}
      {pages.next_page && <a className="button small secondary" href={to(pages.next_page)}>Older</a>}
      <span className="muted small">{pages.total} in all</span>
    </p>
  );
}

function OnTheList({ p, days, invites_on }: { p: Person; days: number; invites_on: boolean }) {
  const mail = `It emails a real person, with a link that works once, for ${days} days.`;
  return (
    <li className="card office-item">
      <h3>{p.email} <span className="pill">{p.status_label}</span></h3>
      <p className="muted small">
        Joined the list {p.joined_list} · {p.confirmed ? `confirmed ${p.confirmed}` : "address not confirmed"} · {p.language}{p.source && ` · from ${p.source}`}
      </p>
      {p.invited && (
        <p className="small">Invited {p.invited}{p.link_until && (p.link_expired ? `; the link stopped working on ${p.link_until}` : `; the link works until ${p.link_until}`)}.</p>
      )}
      {p.status === "unconfirmed" && <p className="muted small">They can be invited once they confirm the address is theirs, from the email the list sent them.</p>}
      <p className="office-acts">
        {invites_on && p.status === "waiting" && <Act id={p.id} to="invite" className="button small" confirm={`Invite ${p.email}? ${mail}`}>Invite</Act>}
        {invites_on && p.status === "invited" && <Act id={p.id} to="invite_again" confirm={`Send ${p.email} a second invitation? They were invited on ${p.invited}. ${mail} The link in the earlier email stops working.`}>Invite again</Act>}
        {p.status === "aside"
          ? <Act id={p.id} to="waiting">Put back</Act>
          : !["joined", "stopped"].includes(p.status) && <Act id={p.id} to="aside">Set aside</Act>}
      </p>
    </li>
  );
}

function Business({ b }: { b: Partner }) {
  return (
    <li className="card office-item">
      <h3>{b.business} <span className="pill">{b.status_label}</span></h3>
      <p className="muted small">
        {b.kind} · wrote {b.written}{b.contacted && ` · contacted ${b.contacted}`}{b.closed && ` · closed ${b.closed}`}
      </p>
      <p className="small">
        {address(b.email)}
        {b.website && <> · <a href={b.website} target="_blank" rel="noopener noreferrer nofollow">{b.website}</a></>}
      </p>
      {b.where && <p className="small">Places: {b.where}</p>}
      {b.note && <p className="office-detail">{b.note}</p>}
      <p className="office-acts">
        {b.status === "new" && <Act id={b.id} to="contacted" className="button small">Mark contacted</Act>}
        {b.status !== "closed" && <Act id={b.id} to="closed">Close</Act>}
        {b.status !== "new" && <Act id={b.id} to={b.status === "closed" && b.contacted ? "contacted" : "new"}>{b.status === "closed" ? "Open again" : "Mark new"}</Act>}
      </p>
    </li>
  );
}

export default function OfficeJoining({ waitlist, partner, q, status, stage, statuses, stages, one, invites_on, days, urls }: Props) {
  const at = Object.fromEntries(Object.entries({ q, status, stage }).filter(([, v]) => v));
  return (
    <>
      <h1>Waiting list and partners</h1>
      <p className="muted">Nobody is written to until you press Invite and say yes. <a href={urls.office}>Back office</a>{one && <> · <a href={urls.all}>Show everything</a></>}</p>
      {!one && (
        <form method="get" action="" className="office-acts office-find" data-native>
          <input type="search" name="q" defaultValue={q} placeholder="Address or business" aria-label="Find an entry" />
          <select name="status" defaultValue={status} aria-label="Waiting list status">
            <option value="">Everyone on the list</option>
            {Object.entries(statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select name="stage" defaultValue={stage} aria-label="Partner status">
            <option value="">All partner enquiries</option>
            {Object.entries(stages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button type="submit" className="button small secondary">Show</button>
        </form>
      )}
      {waitlist && (
        <>
          <h2>Waiting list ({waitlist.total})</h2>
          {!one && <p className="muted small">{Object.entries(waitlist.counts).filter(([, n]) => n > 0).map(([k, n]) => `${statuses[k]}: ${n}`).join(" · ")}</p>}
          {!invites_on && <p className="muted">Signing up isn't by invitation at the moment, so nobody can be invited from here.</p>}
          {waitlist.people.length === 0 ? <p className="empty">Nobody here.</p> : (
            <ul className="office-list">{waitlist.people.map((p) => <OnTheList key={p.id} p={p} days={days} invites_on={invites_on} />)}</ul>
          )}
          <More pages={waitlist} name="page" at={at} />
        </>
      )}
      {partner && (
        <>
          <h2>Partner enquiries ({partner.total})</h2>
          {partner.partners.length === 0 ? <p className="empty">No enquiries here.</p> : (
            <ul className="office-list">{partner.partners.map((b) => <Business key={b.id} b={b} />)}</ul>
          )}
          <More pages={partner} name="more" at={at} />
        </>
      )}
    </>
  );
}
