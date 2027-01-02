/* The back office: what agents proposed, for a person to decide. For the
   people who run the site only, so it is in English. */
import "../../styles/whatson.css";
import type { ReactNode } from "react";
import { Form, PostButton, visit } from "@/lib/router";

interface Row {
  id: number; kind: string; kind_label: string; title: string; detail: string; status: string; status_label: string;
  agent: string; by_app: boolean; readers: number | null; recipient: string; payload: { subject?: string; body?: string; translations?: Record<string, unknown> }; created: string; decided: string | null; decided_by: string; note: string; result: string;
}
interface Reported { id: number; title: string; reports: number }
interface Account {
  username: string; name: string; email: string; joined: string; last_signed_in: string | null; plan: string; free_access: boolean; events_open: number | null;
  subscription: string; renews_or_ends: string | null; source: string; suspended: boolean; runs_site: boolean;
  invited: { key: string; label: string; on: boolean }[];
}
interface TestAccounts {
  ai: { on: boolean; until: string | null; available: boolean; spent_usd: string; budget_usd: string };
  on: boolean; link_minutes: number; link: { username: string; url: string } | null;
  people: { username: string; name: string; home_currency: string; language: string; plan: string; follows: string[] }[];
}
interface Limits { events_open: number; most_events: number }
interface Props {
  waiting: Row[]; to_do: Row[]; decided: Row[]; business_url: string; q: string; accounts: Account[];
  test_accounts: TestAccounts | null; leads: { waiting: number; partners: number; url: string } | null; limits: Limits;
  reports: { events: Reported[]; adventures: Reported[] };
}

function Item({ p, children }: { p: Row; children?: ReactNode }) {
  return (
    <li className="card office-item">
      <p className="muted small">{p.kind_label}{p.agent && ` · from ${p.agent}`} · {p.created}</p>
      <h3>{p.title}</h3>
      {p.detail && <p className="office-detail">{p.detail}</p>}
      {p.kind === "newsletter" && p.payload.subject && (
        <details className="office-letter" open={p.status === "waiting"}>
          <summary>{p.payload.subject}</summary>
          <p className="office-detail">{p.payload.body}</p>
          {p.payload.translations && Object.keys(p.payload.translations).length > 0 && <p className="muted small">Also written in: {Object.keys(p.payload.translations).join(", ")}</p>}
        </details>
      )}
      {p.result && <p className="small">{p.result}</p>}
      {p.decided && <p className="muted small">{p.status_label} by {p.decided_by || "someone"} on {p.decided}{p.note && `: ${p.note}`}</p>}
      {children}
    </li>
  );
}

/* How many events and meetups one person may have coming up in What's on. */
function EventLimit({ limits, account }: { limits: Limits; account?: Account }) {
  const id = `events-limit-${account?.username ?? "all"}`;
  return (
    <Form className="office-acts">
      <input type="hidden" name="do" value="events_limit" />
      {account && <input type="hidden" name="username" value={account.username} />}
      <label htmlFor={id} className="small">{account ? "Events coming up, at most" : "Events and meetups one person may have coming up"}</label>
      <input id={id} type="number" name="number" min={1} max={limits.most_events} required={!account} className="office-number"
        defaultValue={account ? account.events_open ?? "" : limits.events_open} placeholder={account ? String(limits.events_open) : undefined} />
      <button type="submit" className="button small secondary">Save</button>
      {account && <span className="muted small">{account.events_open === null ? `On the limit for everyone (${limits.events_open}).` : "Empty puts them back on the limit for everyone."}</span>}
    </Form>
  );
}

function Accounts({ q, accounts, limits }: { q: string; accounts: Account[]; limits: Limits }) {
  return (
    <>
      <h2>Accounts</h2>
      <form method="get" action="" className="office-acts" data-native>
        <input type="search" name="q" defaultValue={q} placeholder="Username, email or name" aria-label="Find an account" />
        <button type="submit" className="button small secondary">Find</button>
      </form>
      {q && accounts.length === 0 && <p className="empty">No account matches.</p>}
      <ul className="office-list">
        {accounts.map((a) => (
          <li className="card office-item" key={a.username}>
            <h3>{a.name || a.username} {a.suspended && <span className="pill">Suspended</span>}</h3>
            <p className="muted small">{a.username} · {a.email || "no email"} · joined {a.joined} · last signed in {a.last_signed_in ?? "never"}{a.source && ` · from ${a.source}`}</p>
            <p className="small">Plan: {a.plan}{a.free_access && " (free access)"}{a.subscription && ` · subscription ${a.subscription.toLowerCase()}`}{a.renews_or_ends && `, renews or ends ${a.renews_or_ends}`}</p>
            {a.runs_site ? <p className="muted small">Runs the site: change this account in the admin.</p> : (
              <p className="office-acts">
                {a.suspended
                  ? <PostButton to="" data={{ do: "restore", username: a.username }} className="button small secondary">Restore</PostButton>
                  : <PostButton to="" data={{ do: "suspend", username: a.username }} danger confirm={`Suspend ${a.username}? They are signed out and can't sign in until you restore them. Nothing is deleted.`} className="button small secondary">Suspend</PostButton>}
                {a.free_access
                  ? <PostButton to="" data={{ do: "unfree", username: a.username }} className="button small secondary">End free access</PostButton>
                  : <PostButton to="" data={{ do: "free", username: a.username }} className="button small secondary">Give free access</PostButton>}
              </p>
            )}
            {a.invited.length > 0 && (
              <p className="office-acts">
                By invitation:
                {a.invited.map((f) => (
                  <label className="check" key={f.key}>
                    <input type="checkbox" checked={f.on} onChange={(ev) => visit("", { method: "post", data: { do: ev.target.checked ? "invite" : "uninvite", username: a.username, feature: f.key }, keepScroll: true })} /> {f.label}
                  </label>
                ))}
              </p>
            )}
            <EventLimit limits={limits} account={a} />
          </li>
        ))}
      </ul>
    </>
  );
}

/* Made-up people for trying the site out, walled off from real ones. Off until
   switched on here; the only way into one is a link that works once. */
function TestPeople({ t }: { t: TestAccounts }) {
  return (
    <>
      <h2>Test accounts {t.on ? <span className="pill">On</span> : <span className="pill">Off</span>}</h2>
      <p className="muted small">
        Made-up people for trying the site out. They can't find, follow, invite or email real people, and are left out of every count.
        None has a password: a sign-in link works once, for {t.link_minutes} minutes, and only while this is on.
      </p>
      <p className="office-acts">
        {t.on
          ? <PostButton to="" data={{ do: "test_off" }} className="button small secondary">Turn off</PostButton>
          : <PostButton to="" data={{ do: "test_on" }} confirm="Turn the test accounts on? Sign-in links can then be made for them, here and through your connector." className="button small">Turn on</PostButton>}
        {t.people.length > 0 && (
          <PostButton to="" data={{ do: "test_reset" }} danger confirm="Reset the test accounts? Everything they made is deleted and the set is built again. Real accounts are not touched." className="button small secondary">Reset</PostButton>
        )}
      </p>
      {t.on && (
        <div className="card office-item">
          <h3>AI for test accounts {t.ai.on ? <span className="pill">On</span> : <span className="pill">Off</span>}</h3>
          <p className="muted small">
            {t.ai.on && t.ai.until
              ? <>On until {new Date(t.ai.until).toLocaleString("en", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}, then off by itself. </>
              : "Lets the test accounts use the assistant, research and guides. It turns itself off after a day. "}
            ${t.ai.spent_usd} of ${t.ai.budget_usd} used this month by all of them together. What they have written about a place is never shown to real people.
          </p>
          {t.ai.available || t.ai.on
            ? (
              <p className="office-acts">
                {t.ai.on
                  ? <PostButton to="" data={{ do: "test_ai_off" }} className="button small secondary">Turn AI off</PostButton>
                  : <PostButton to="" data={{ do: "test_ai_on" }} confirm={`Turn AI on for the test accounts for a day? It costs real money: about $${t.ai.budget_usd} a month at most.`} className="button small">Turn AI on for a day</PostButton>}
              </p>
            )
            : <p className="muted small">Not available: AI isn't set up on this server, or the test accounts' budget is 0.</p>}
        </div>
      )}
      {t.link && (
        <div className="card office-item">
          <h3>Sign-in link for {t.link.username}</h3>
          <p className="muted small">Works once, for {t.link_minutes} minutes. It is not shown again. Open it in the browser you test with.</p>
          <p className="office-acts">
            <input type="text" readOnly value={t.link.url} aria-label="Sign-in link" style={{ flex: "1 1 24rem", minWidth: 0 }} onFocus={(e) => e.currentTarget.select()} />
            <button type="button" className="button small secondary" onClick={() => { void navigator.clipboard?.writeText(t.link!.url); }}>Copy</button>
          </p>
        </div>
      )}
      <ul className="office-list">
        {t.people.map((p) => (
          <li className="card office-item" key={p.username}>
            <h3>{p.name}</h3>
            <p className="muted small">{p.username} · {p.home_currency} · {p.language} · {p.plan} plan · follows {p.follows.length ? p.follows.join(", ") : "nobody"}</p>
            {t.on && <p className="office-acts"><PostButton to="" data={{ do: "test_link", username: p.username }} className="button small secondary">Make a sign-in link</PostButton></p>}
          </li>
        ))}
      </ul>
    </>
  );
}

export default function Office({ waiting, to_do, decided, reports, business_url, q, accounts, test_accounts, leads, limits }: Props) {
  const open = reports.events.length + reports.adventures.length;
  return (
    <>
      <h1>Back office</h1>
      <p className="muted">Agents read figures and reports and propose; nothing here happens until you approve it. <a href={business_url}>Business figures</a> · <a href="/admin/">Admin</a></p>

      {leads && (
        <p className="office-acts">
          <a className="button small secondary" href={leads.url}>Waiting list and partners</a>
          <span className="muted small">{leads.waiting} to invite · {leads.partners} new partner {leads.partners === 1 ? "enquiry" : "enquiries"}</span>
        </p>
      )}

      <h2>Waiting for you ({waiting.length})</h2>
      {waiting.length === 0 ? <p className="empty">Nothing waiting.</p> : (
        <ul className="office-list">
          {waiting.map((p) => (
            <Item p={p} key={p.id}>
              <p className="office-acts">
                <PostButton to="" data={{ do: "approve", id: p.id }} className="button small">{p.by_app ? "Approve and do it" : "Approve"}</PostButton>
                <PostButton to="" data={{ do: "decline", id: p.id }} className="button small secondary">Decline</PostButton>
                {p.kind === "newsletter" && <PostButton to="" data={{ do: "test", id: p.id }} className="button small secondary">Send me a test</PostButton>}
                {p.readers !== null && <span className="muted small">Approving sends it to {p.readers} confirmed {p.readers === 1 ? "address" : "addresses"}.</span>}
                {p.recipient && <span className="muted small">Approving emails an invitation to {p.recipient}.</span>}
                {!p.by_app && <span className="muted small">Approving records your go-ahead; it is then carried out by the agent or by hand.</span>}
              </p>
            </Item>
          ))}
        </ul>
      )}

      {to_do.length > 0 && (
        <>
          <h2>Approved, still to be done ({to_do.length})</h2>
          <ul className="office-list">
            {to_do.map((p) => (
              <Item p={p} key={p.id}>
                <p className="office-acts"><PostButton to="" data={{ do: "done", id: p.id, result: "Done by hand." }} className="button small secondary">I did this</PostButton></p>
              </Item>
            ))}
          </ul>
        </>
      )}

      <Accounts q={q} accounts={accounts} limits={limits} />

      <h2>Limits</h2>
      <div className="card office-item">
        <EventLimit limits={limits} />
        <p className="muted small">For everyone, from 1 to {limits.most_events}. To give one person a different number, find their account above.</p>
      </div>

      {test_accounts && <TestPeople t={test_accounts} />}

      <h2>Open reports ({open})</h2>
      {open === 0 ? <p className="empty">No open reports.</p> : (
        <ul className="office-list">
          {reports.events.map((e) => <li className="card" key={`e${e.id}`}>Event or meetup: {e.title} · reported by {e.reports}</li>)}
          {reports.adventures.map((a) => <li className="card" key={`a${a.id}`}>Community adventure: {a.title} · reported by {a.reports}</li>)}
        </ul>
      )}

      {decided.length > 0 && (
        <>
          <h2>Recently decided</h2>
          <ul className="office-list">{decided.map((p) => <Item p={p} key={p.id} />)}</ul>
        </>
      )}
    </>
  );
}
