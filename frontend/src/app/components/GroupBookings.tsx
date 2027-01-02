/* The Bookings tab of a group trip: what people chose to share, who still
   needs a way there or a bed, and budgets. Costs never come here. */
import { type Me, type Member, Section } from "./GroupBits";
import { Form, PostButton } from "../lib/router";
import { list, t, T } from "../../i18n";

export interface SharedBooking {
  id: number; kind: string; icon: string; title: string; provider: string; reference: string; when: string; seat: string;
  by: string; for: string[]; mine: boolean; url: string; edit_url: string | null;
}
export interface BookingsData {
  shared: SharedBooking[]; mine: { id: number; label: string; when: string }[];
  no_transport: string[]; no_bed: string[]; add_url: string | null; money_url: string | null;
}
export interface Budgets {
  shared: { name: string; text: string }[];
  range: { low: string; typical: string; currency: string; count: number } | null;
  levels: Record<string, number> | null; given: number; of: number; mine: string;
}


export function GroupBookings({ data, budgets, members, me, to, meUrl }: {
  data: BookingsData; budgets: Budgets; members: Member[]; me: Me; to: string; meUrl: string;
}) {
  const travellers = members.filter((m) => m.role !== "viewer");
  const sorted = data.no_transport.length === 0 && data.no_bed.length === 0;
  return (
    <>
      <Section title={t("Bookings")} count={data.shared.length || undefined}>
        {data.shared.length > 0 && (
          <div className={`card g-missing${sorted ? " ok" : ""}`}>
            {sorted ? <p>{t("Everyone has a way there and a bed, going by what's shared here.")}</p> : (
              <>
                {data.no_transport.length > 0 && <p><b>{t("No flight or train shared yet:")}</b> {list(data.no_transport)}</p>}
                {data.no_bed.length > 0 && <p><b>{t("No bed shared yet:")}</b> {list(data.no_bed)}</p>}
              </>
            )}
          </div>
        )}
        {data.shared.length === 0 && (
          <p className="empty">{t("Nothing shared yet. When someone shares a booking, everyone sees when, where and the reference, never what it cost.")}</p>
        )}
        <ul className="g-bookings">
          {data.shared.map((b) => (
            <li key={b.id} className="card g-booking" data-opens={b.url}>
              <span className="g-kind" aria-hidden="true">{b.icon}</span>
              <div>
                <div className="g-booking-head"><strong><a href={b.url}>{b.title}</a></strong>{b.reference && <code className="ref">{b.reference}</code>}</div>
                <div className="small">{b.when}{b.provider && ` · ${b.provider}`}{b.seat && ` · ${b.seat}`}</div>
                <div className="small muted">
                  {b.mine ? t("Booked by you") : t("Booked by {by}", { by: b.by })} · {b.for.length ? t("for {people}", { people: list(b.for) }) : t("for everyone")}
                  {b.mine && (
                    <> · {b.edit_url && <><a href={b.edit_url}>{t("Edit")}</a> · </>}
                      <PostButton to={to} data={{ do: "booking_unshare", id: b.id }} className="link muted">{t("Stop sharing")}</PostButton></>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
        {me.can_post && (
          <details className="g-fold card">
            <summary><T text="<span>+</span>Share one of your bookings" span={<span className="g-plus" aria-hidden="true" />} /></summary>
            {data.mine.length > 0 ? (
              <Form action={to} keepScroll className="form">
                <input type="hidden" name="do" value="booking_share" />
                <div className="field">
                  <label htmlFor="g-share-booking">{t("Which booking")}</label>
                  <select id="g-share-booking" name="id" required defaultValue="">
                    <option value="" disabled>{t("Pick one…")}</option>
                    {data.mine.map((b) => <option key={b.id} value={b.id}>{b.label} · {b.when}</option>)}
                  </select>
                </div>
                <fieldset className="field checks">
                  <legend>{t("Who it is for")}</legend>
                  <div>
                    {travellers.map((m) => (
                      <label key={m.id} className="check"><input type="checkbox" name="for" value={m.id} defaultChecked={m.you} /> {m.you ? t("Me") : m.name}</label>
                    ))}
                  </div>
                  <small className="muted">{t("Nobody ticked means everyone. The group sees when, where and the reference. The cost, your notes, the documents on it and the manage link stay with you.")}</small>
                </fieldset>
                <div className="form-actions"><button type="submit" className="button">{t("Share with the group")}</button></div>
              </Form>
            ) : (
              <p className="muted small">{t("You have no upcoming bookings that aren't in another trip.")}{" "}
                {data.add_url ? <a href={data.add_url}>{t("Add a booking")}</a> : <><T text="Bookings are part of <a>Plus</a>." a={<a href="/pricing/" />} /></>}</p>
            )}
          </details>
        )}
      </Section>

      <Section title={t("Budgets")} aside={<a className="button secondary small" href={meUrl}>{budgets.mine ? t("Change mine") : t("Set mine")}</a>}>
        <div className="card g-budget">
          {budgets.range ? (
            <p className="g-range">
              <span>{t("Comfortable for everyone")}</span>
              <b><T text="up to {low} {currency}" low={budgets.range.low} currency={budgets.range.currency} /></b>
              {budgets.range.typical !== budgets.range.low && <span className="muted"><T text="Most could go to {typical} {currency}." typical={budgets.range.typical} currency={budgets.range.currency} /></span>}
            </p>
          ) : (
            <p className="muted">
              {budgets.given === 0 ? t("Nobody has set a budget yet.") : t("{given} of {of} have set a budget.", { given: budgets.given, of: budgets.of })}{" "}{t("A range for the group shows once three people have given an amount, so nobody's can be worked out.")}
            </p>
          )}
          {budgets.levels && (
            <p className="small">{Object.entries(budgets.levels).filter(([, n]) => n > 0).map(([label, n]) => `${n} × ${label.toLowerCase()}`).join(" · ")}</p>
          )}
          {budgets.shared.length > 0 && (
            <ul className="g-shared-budgets small">
              {budgets.shared.map((b) => <li key={b.name}><b>{b.name}</b> {b.text}</li>)}
            </ul>
          )}
          <p className="small muted">
            {t("Yours: {budget}.", { budget: budgets.mine || t("not set") })}{" "}{t("Each budget is private unless its owner shows it; the range never says whose is lowest.")}
          </p>
        </div>
        <p className="muted small">
          {data.money_url
            ? <T text="Shared costs aren't tracked on this page yet. Split what you paid and settle up under <a>Money</a>, as for any other trip." a={<a href={data.money_url} />} />
            : <T text="Shared costs aren't tracked on this page yet. Split what you paid and settle up under <a>Money (Plus)</a>, as for any other trip." a={<a href="/pricing/" />} />}
        </p>
      </Section>
    </>
  );
}
