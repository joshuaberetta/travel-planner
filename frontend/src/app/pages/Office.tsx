/* The back office: what agents proposed, for a person to decide. For the
   people who run the site only, so it is in English. */
import "../../styles/whatson.css";
import type { ReactNode } from "react";
import { PostButton } from "@/lib/router";

interface Row {
  id: number; kind: string; kind_label: string; title: string; detail: string; status: string; status_label: string;
  agent: string; by_app: boolean; readers: number | null; payload: { subject?: string; body?: string; translations?: Record<string, unknown> }; created: string; decided: string | null; decided_by: string; note: string; result: string;
}
interface Reported { id: number; title: string; reports: number }
interface Account {
  username: string; name: string; email: string; joined: string; last_signed_in: string | null; plan: string; free_access: boolean;
  subscription: string; renews_or_ends: string | null; source: string; suspended: boolean; runs_site: boolean;
}
interface TestAccounts {
  on: boolean; link_minutes: number; link: { username: string; url: string } | null;
  people: { username: string; name: string; home_currency: string; language: string; plan: string; follows: string[] }[];
}
interface Props {
  waiting: Row[]; to_do: Row[]; decided: Row[]; business_url: string; q: string; accounts: Account[];
  test_accounts: TestAccounts | null;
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

function Accounts({ q, accounts }: { q: string; accounts: Account[] }) {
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
                  : <PostButton to="" data={{ do: "suspend", username: a.username }} confirm={`Suspend ${a.username}? They are signed out and can't sign in until you restore them. Nothing is deleted.`} className="button small secondary">Suspend</PostButton>}
                {a.free_access
                  ? <PostButton to="" data={{ do: "unfree", username: a.username }} className="button small secondary">End free access</PostButton>
                  : <PostButton to="" data={{ do: "free", username: a.username }} className="button small secondary">Give free access</PostButton>}
              </p>
            )}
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
          <PostButton to="" data={{ do: "test_reset" }} confirm="Reset the test accounts? Everything they made is deleted and the set is built again. Real accounts are not touched." className="button small secondary">Reset</PostButton>
        )}
      </p>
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

export default function Office({ waiting, to_do, decided, reports, business_url, q, accounts, test_accounts }: Props) {
  const open = reports.events.length + reports.adventures.length;
  return (
    <>
      <h1>Back office</h1>
      <p className="muted">Agents read figures and reports and propose; nothing here happens until you approve it. <a href={business_url}>Business figures</a> · <a href="/admin/">Admin</a></p>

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

      <Accounts q={q} accounts={accounts} />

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
