/* Net worth: for now, the accounts whose totals will make it up. */
import { useState } from "react";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Icon } from "@/components/Icon";
import { Form, PostButton } from "@/lib/router";
import { t } from "../i18n";

interface Holding {
  code: string; name: string; currency: string; kind: string; kind_label: string;
  counts: boolean; locked_until: string; locked_label: string; closed: boolean;
}
interface Props {
  holdings: Holding[]; kinds: [string, string][]; currencies: string[]; home: string; account_url: string;
}

export default function Worth(p: Props) {
  const open = p.holdings.filter((h) => !h.closed), closed = p.holdings.filter((h) => h.closed);
  const [editing, setEditing] = useState(open.length ? "" : "new");
  return (
    <div className="narrow">
      <h1>{t("Net worth")}</h1>
      <p className="lede">{t("One total for each account. Only you see it: no follower, no trip and not Vee. Names and amounts are stored sealed.")}</p>
      <h2>{t("Accounts")}</h2>
      {open.length === 0 && <p className="muted">{t("Add the accounts you want to follow: a broker, a pension, a savings account, a loan. No account numbers are needed.")}</p>}
      <ul className="fw-list">
        {open.map((h, n) => editing === h.code
          ? <li key={h.code}><Edit {...p} holding={h} done={() => setEditing("")} /></li>
          : <Row key={h.code} {...p} holding={h} first={n === 0} last={n === open.length - 1} edit={() => setEditing(h.code)} />)}
      </ul>
      {editing === "new"
        ? <Edit {...p} done={() => setEditing("")} />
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
                  <PostButton to={p.account_url} data={{ do: "remove", code: h.code }} className="link danger" confirm={t("Remove this account for good?")}>{t("Remove")}</PostButton>
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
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
            {kinds.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></p>
        <p><label htmlFor={`fw-cur-${id}`}>{t("Currency")}</label>
          <CurrencySelect id={`fw-cur-${id}`} name="currency" codes={currencies} defaultValue={h?.currency ?? home} /></p>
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
