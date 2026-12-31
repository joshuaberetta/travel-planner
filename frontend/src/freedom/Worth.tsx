/* Net worth: the newest total, how it got there, and the accounts behind it. */
import { useEffect, useRef, useState } from "react";
import { money } from "@/components/CostForm";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Icon } from "@/components/Icon";
import { Form, PostButton, useShared } from "@/lib/router";
import { number, t, T, tn } from "../i18n";
import { Chart } from "./Chart";
import { Goal, type GoalData } from "./Goal";

interface Holding {
  code: string; name: string; currency: string; kind: string; kind_label: string;
  counts: boolean; locked_until: string; locked_label: string; closed: boolean; used: boolean;
}
/** One check with its sums, in the main currency. Debts have their minus. */
export interface State {
  url: string; date: string; label: string; total: number; free: number; note: string;
  kinds: Record<"invested" | "locked" | "cash" | "owed" | "debt", number>;
  change: number | null; new_money: number | null; market: number | null; only_one?: string[];
}
interface Props {
  checks: State[]; currency: string; check_url: string; not_shown: number;
  check_due: boolean; goal: GoalData | null; goal_url: string; closed_goals: { id: number; amount: number; currency: string; closed: string }[];
  import_url: string; imports: { code: string; checks: number; made: string; first: string; last: string }[];
  holdings: Holding[]; kinds: [string, string][]; currencies: string[]; home: string; account_url: string;
}

export default function Worth(p: Props) {
  const open = p.holdings.filter((h) => !h.closed), closed = p.holdings.filter((h) => h.closed);
  const [editing, setEditing] = useState(open.length ? "" : "new");
  // The form closes when its own save went through, and at nothing else: moving
  // another account, or a save that was refused, leaves what was typed.
  const sent = useRef(false), { messages } = useShared();
  useEffect(() => {
    if (!sent.current) return;
    sent.current = false;
    if (!messages.some((m) => m.level.includes("error"))) setEditing(p.holdings.some((h) => !h.closed) ? "" : "new");
  }, [p.holdings]); // eslint-disable-line react-hooks/exhaustive-deps
  const saving = () => { sent.current = true; };
  const now = p.checks[p.checks.length - 1];
  return (
    <div className="narrow fw">
      <h1>{t("Net worth")}</h1>
      <p className="lede">{t("One total for each account. Only you see it: no follower, no trip and not Vee. Names and amounts are stored sealed.")}</p>
      {now && <Now now={now} currency={p.currency} />}
      {p.check_due && <p className="fw-old">{t("Add this month's check.")}</p>}
      {open.length > 0 && <p><a className={`button${now && !p.check_due ? " secondary" : ""}`} href={p.check_url}>{now ? t("Add a check") : t("Add the first check")}</a></p>}
      {p.checks.length > 1 && <Chart checks={p.checks} currency={p.currency} names={Object.fromEntries(p.kinds)} />}
      {(open.length > 0 || p.goal) && <Goal goal={p.goal} url={p.goal_url} />}
      {now && <History checks={p.checks} />}
      {p.not_shown > 0 && <p className="muted small">{t("Checks from before you changed your main currency, on days without an exchange rate, are not shown: {count}.", { count: p.not_shown })}</p>}
      <Earlier {...p} />
      <h2>{t("Accounts")}</h2>
      {open.length === 0 && <p className="muted">{t("Add the accounts you want to follow: a broker, a pension, a savings account, a loan. No account numbers are needed.")}</p>}
      <ul className="fw-list">
        {open.map((h, n) => editing === h.code
          ? <li key={h.code} onSubmit={saving}><Edit {...p} holding={h} done={() => setEditing("")} /></li>
          : <Row key={h.code} {...p} holding={h} first={n === 0} last={n === open.length - 1} edit={() => setEditing(h.code)} />)}
      </ul>
      {editing === "new"
        ? <div onSubmit={saving}><Edit {...p} done={() => setEditing("")} /></div>
        : <p><button type="button" className="button secondary" onClick={() => setEditing("new")}>{t("Add an account")}</button></p>}
      {closed.length > 0 && (
        <details>
          <summary>{t("Closed accounts")}</summary>
          <ul className="fw-list">
            {closed.map((h) => (
              <li key={h.code} className="fw-row">
                <span className="fw-name">{h.name} <small className="muted">{h.currency} · {h.kind_label}</small></span>
                <span className="fw-acts">
                  <PostButton to={p.account_url} data={{ do: "open", code: h.code }} className="link">{t("Open again")}</PostButton>
                  {!h.used && <PostButton to={p.account_url} data={{ do: "remove", code: h.code }} className="link danger" confirm={t("Remove this account for good?")}>{t("Remove")}</PostButton>}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {p.closed_goals.length > 0 && (
        <details>
          <summary>{t("Closed goals")}</summary>
          <ul className="fw-list">
            {p.closed_goals.map((g) => (
              <li key={g.id} className="fw-row">
                <span className="fw-name"><bdi>{money(g.amount, g.currency)} {g.currency}</bdi> <small className="muted">{t("Closed on {day}", { day: g.closed })}</small></span>
                <span className="fw-acts"><PostButton to={p.goal_url} data={{ do: "remove", id: g.id }} className="link danger" confirm={t("Delete this closed goal for good?")}>{t("Delete")}</PostButton></span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** For the table: without cents, so that it fits a phone. Each check has them. */
const whole = (n: number) => number(n, { maximumFractionDigits: 0, useGrouping: "always" } as Intl.NumberFormatOptions);
const plus = (n: number) => (Math.round(n) > 0 ? "+" : "") + whole(n);
const signed = (n: number, currency: string) => <bdi>{n > 0 ? "+" : ""}{money(n, currency)}</bdi>;

function Now({ now, currency }: { now: State; currency: string }) {
  return (
    <section className="card fw-now" aria-label={t("The newest check")}>
      <p className="muted">{now.label}</p>
      <p className="fw-big"><bdi>{money(now.total, currency)}</bdi> <small>{currency}</small></p>
      {now.change !== null && (
        <p>
          <T text="{change} since the check before." change={signed(now.change, currency)} />{" "}
          {now.new_money !== null && now.only_one?.length
            ? <T text="You put in {added}. Not in both checks: {accounts}. So what prices and rates did can't be told apart." added={signed(now.new_money, currency)} accounts={<bdi>{now.only_one.join(", ")}</bdi>} />
            : now.new_money !== null && now.market !== null
            ? <T text="You put in {added}; prices and rates did the other {market}." added={signed(now.new_money, currency)} market={signed(now.market, currency)} />
            : <span className="muted">{t("Say what you put in to see what the market did.")}</span>}
        </p>
      )}
      <dl className="fw-split">
        <div><dt>{t("Free, after debts")}</dt><dd><bdi>{money(now.free, currency)}</bdi></dd></div>
        {now.kinds.locked !== 0 && <div><dt>{t("Locked away")}</dt><dd><bdi>{money(now.kinds.locked, currency)}</bdi></dd></div>}
        {now.kinds.owed !== 0 && <div><dt>{t("Owed to you")}</dt><dd><bdi>{money(now.kinds.owed, currency)}</bdi></dd></div>}
      </dl>
    </section>
  );
}

function History({ checks }: { checks: State[] }) {
  const [all, setAll] = useState(false);
  const rows = checks.toReversed();
  return (
    <section>
      <h2>{t("Checks")}</h2>
      <div className="table-wrap">
        <table className="money fw-table">
          <thead><tr><th>{t("Day")}</th><th>{t("Total")}</th><th>{t("Difference")}</th><th>{t("Put in")}</th></tr></thead>
          <tbody>
            {(all ? rows : rows.slice(0, 12)).map((c) => (
              <tr key={c.url}>
                <td><a href={c.url}>{c.label}</a>{c.note && <small className="muted">{c.note}</small>}</td>
                <td><bdi>{whole(c.total)}</bdi></td>
                <td><bdi>{c.change === null ? "" : plus(c.change)}</bdi></td>
                <td><bdi>{c.new_money === null ? "" : plus(c.new_money)}</bdi></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!all && rows.length > 12 && <p><button type="button" className="link" onClick={() => setAll(true)}>{t("Show all {count}", { count: rows.length })}</button></p>}
    </section>
  );
}

function Earlier({ import_url, imports }: Props) {
  return (
    <>
      <p><a href={import_url}>{t("Add earlier months from a list")}</a></p>
      {imports.length > 0 && (
        <details>
          <summary>{t("Months you added from a list")}</summary>
          <ul className="fw-list">
            {imports.map((x) => (
              <li key={x.code} className="fw-row">
                <span className="fw-name">{tn("{n} check", "{n} checks", x.checks)} <small className="muted">{t("{first} to {last}, added on {made}", x)}</small></span>
                <span className="fw-acts">
                  <PostButton to={import_url} data={{ do: "undo", code: x.code }} className="link danger" confirm={t("Take out all these checks, also those you changed since, and the accounts that came with them? This can't be undone.")}>{t("Take them out")}</PostButton>
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function Row({ holding: h, first, last, edit, account_url }: Props & { holding: Holding; first: boolean; last: boolean; edit: () => void }) {
  return (
    <li className="fw-row">
      <span className="fw-name">
        <strong>{h.name}</strong>
        <small className="muted">
          {h.currency} · {h.kind_label}
          {h.locked_until && <> · {t("locked until {date}", { date: h.locked_label })}</>}
          {h.counts && <> · {t("counts towards the goal")}</>}
        </small>
      </span>
      <span className="fw-acts">
        {!first && <PostButton to={account_url} data={{ do: "up", code: h.code }} className="link fw-turn" aria-label={t("Move {name} up", { name: h.name })}><Icon name="chevron" /></PostButton>}
        {!last && <PostButton to={account_url} data={{ do: "down", code: h.code }} className="link fw-turn down" aria-label={t("Move {name} down", { name: h.name })}><Icon name="chevron" /></PostButton>}
        <button type="button" className="link" onClick={edit} aria-label={t("Change {name}", { name: h.name })}>{t("Change")}</button>
      </span>
    </li>
  );
}

function Edit({ holding: h, kinds, currencies, home, account_url, done }: Props & { holding?: Holding; done: () => void }) {
  const id = h?.code ?? "new";
  const [kind, setKind] = useState(h?.kind ?? "invested");
  const [counts, setCounts] = useState(h?.counts ?? true);
  return (
    <Form action={account_url} className="card form" keepScroll>
      <input type="hidden" name="code" value={h?.code ?? ""} />
      <p><label htmlFor={`fw-name-${id}`}>{t("Name")}</label>
        <input id={`fw-name-${id}`} name="name" defaultValue={h?.name ?? ""} maxLength={80} required autoComplete="off" /></p>
      <div className="form-grid">
        <p><label htmlFor={`fw-kind-${id}`}>{t("Kind")}</label>
          <select id={`fw-kind-${id}`} name="kind" value={kind} onChange={(ev) => { setKind(ev.target.value); if (!h) setCounts(ev.target.value === "invested"); }}>
            {kinds.filter(([value]) => !h?.used || (value === "debt") === (h.kind === "debt")).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></p>
        <p><label htmlFor={`fw-cur-${id}`}>{t("Currency")}</label>
          <CurrencySelect id={`fw-cur-${id}`} name="currency" codes={h?.used ? [h.currency] : currencies} defaultValue={h?.currency ?? home} /></p>
      </div>
      {(kind === "locked" || h?.locked_until) && (
        <p><label htmlFor={`fw-until-${id}`}>{t("Locked until (if you know)")}</label>
          <input id={`fw-until-${id}`} name="locked_until" type="date" defaultValue={h?.locked_until} /></p>
      )}
      <p><label className="check"><input type="checkbox" name="counts" checked={counts} onChange={(ev) => setCounts(ev.target.checked)} /> {t("Counts towards your freedom goal")}</label></p>
      <div className="form-actions">
        <button type="submit" className="button">{t("Save")}</button>
        <button type="button" className="link" onClick={done}>{t("Cancel")}</button>
        {h && <PostButton to={account_url} data={{ do: "close", code: h.code }} className="link">{t("Close this account")}</PostButton>}
      </div>
    </Form>
  );
}
