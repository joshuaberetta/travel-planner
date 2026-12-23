/* A business's own page: the events it runs, how often each was shown to travellers and
   its link opened, and featuring. Counts only; nobody is named. */
import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/Icon";
import { Empty, PageHead } from "@/components/bits";
import { report } from "@/lib/errors";
import { loadPaddle } from "@/lib/paddle";
import { Form, notify, PostButton } from "@/lib/router";
import { locale, T, t, tn } from "../../../i18n";
import "../../../styles/whatson.css";

interface Row {
  id: number; title: string; city: string; starts: string; ends: string; past: boolean; hidden: boolean;
  shown: number; opened: number; shown_month: number; opened_month: number; featured_until: string; asked: boolean; ref: string;
}
interface Bought { title: string; days: number; until: string; amount: string; on: string }
interface Props {
  provider: { name: string; website: string; claims_waiting: number; events: Row[]; purchases: Bought[] } | null;
  price: string; days: number;
  checkout: { price: string; token: string; sandbox: boolean; ref: string; email: string } | null;
  just_paid: boolean;
  urls: { add: string; whats_on: string };
}

const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" });

function Details({ name = "", website = "", button }: { name?: string; website?: string; button: string }) {
  return (
    <Form className="provider-form">
      <input type="hidden" name="do" value="register" />
      <label htmlFor="pv-name">{t("Business name")}</label>
      <input id="pv-name" name="name" required maxLength={120} defaultValue={name} autoComplete="organization" />
      <label htmlFor="pv-site">{t("Website")}</label>
      <input id="pv-site" name="website" maxLength={300} defaultValue={website} placeholder="https://" autoComplete="url" />
      <div><button type="submit" className="button">{button}</button></div>
    </Form>
  );
}

export default function Provider({ provider, price, days, checkout, just_paid, urls }: Props) {
  const [opening, setOpening] = useState(false);
  const ready = useRef(false);
  useEffect(() => { if (checkout) void loadPaddle().catch(() => undefined); }, [checkout]);

  const buy = async (row: Row) => {
    if (!checkout) return;
    setOpening(true);
    try {
      const api = await loadPaddle();
      if (!ready.current) {
        if (checkout.sandbox) api.Environment.set("sandbox");
        api.Initialize({ token: checkout.token, eventCallback: (e) => { if (e.name === "checkout.completed") location.href = "/provider/?paid=1"; } });
        ready.current = true;
      }
      api.Checkout.open({
        items: [{ priceId: checkout.price, quantity: 1 }],
        customData: { ref: checkout.ref, feature: row.ref },
        settings: { successUrl: `${location.origin}/provider/?paid=1` },
        ...(checkout.email ? { customer: { email: checkout.email } } : {}),
      });
    } catch (err) {
      report(err);
      notify(t("The checkout didn't open. Check that nothing is blocking paddle.com, then try again."));
    } finally {
      setOpening(false);
    }
  };

  if (!provider) {
    return (
      <>
        <PageHead title={t("For event organisers")} />
        <p className="lede">{t("If you run events, tours or classes, list them here as their organiser. Travellers who will be in town on those days see them in What's on, with your name on each.")}</p>
        <ul className="pv-points">
          <li>{t("Listing is free. Each event carries “From the organiser” and your name, so nobody takes it for independent research.")}</li>
          <li>{t("You see how often each event was shown and how often its link was opened. Counts only: never who.")}</li>
          <li>{t("Featuring puts an event first in its city for {n} days, labelled Featured, for {price}.", { n: days, price })}</li>
        </ul>
        <div className="card"><Details button={t("Set up my organiser page")} /></div>
      </>
    );
  }

  const coming = provider.events.filter((e) => !e.past);
  const past = provider.events.filter((e) => e.past);
  const item = (e: Row) => (
    <li key={e.id} className="card pv-event">
      <div>
        <h3>{e.title}</h3>
        <p className="muted small">{e.city} · {e.starts === e.ends ? day(e.starts) : `${day(e.starts)} – ${day(e.ends)}`}{e.hidden && ` · ${t("Taken off by the site")}`}</p>
      </div>
      <dl className="pv-counts">
        <div><dt>{t("Shown")}</dt><dd>{e.shown.toLocaleString(locale())}</dd><dd className="muted small">{t("{n} in the last 30 days", { n: e.shown_month })}</dd></div>
        <div><dt>{t("Link opened")}</dt><dd>{e.opened.toLocaleString(locale())}</dd><dd className="muted small">{t("{n} in the last 30 days", { n: e.opened_month })}</dd></div>
      </dl>
      {!e.past && !e.hidden && (
        <div className="pv-feature">
          {e.featured_until && <span className="on-flag">{t("Featured until {date}", { date: day(e.featured_until) })}</span>}
          {checkout
            ? <button type="button" className="button secondary small" disabled={opening} onClick={() => void buy(e)}>{e.featured_until ? t("Add {n} more days for {price}", { n: days, price }) : t("Feature for {n} days · {price}", { n: days, price })}</button>
            : e.asked
              ? <span className="muted small">{t("You've asked to feature this. We'll be in touch by email.")}</span>
              : !e.featured_until && <PostButton to="" data={{ do: "ask", id: e.id }} className="button secondary small">{t("Ask to feature this")}</PostButton>}
        </div>
      )}
    </li>
  );

  return (
    <>
      <PageHead title={provider.name}>
        <a className="button secondary small" href={urls.add}><Icon name="plus" />{t("Add an event")}</a>
      </PageHead>
      {just_paid && <p className="note" role="status">{t("Thank you. The event is featured as soon as the payment is confirmed, usually within a minute. Paddle emails the invoice.")}</p>}
      <p className="lede">{t("Your events as travellers see them in What's on, with how often each was shown to someone who'll be in town and how often its link was opened.")}</p>
      {provider.claims_waiting > 0 && <p className="muted">{tn("{n} event you asked for is being checked.", "{n} events you asked for are being checked.", provider.claims_waiting)}</p>}

      {provider.events.length === 0 && (
        <Empty><T text="No events yet. <a>Add one</a>, or find one of yours in <b>What's on</b> and choose “This is my event”." a={<a href={urls.add} />} b={<a href={urls.whats_on} />} /></Empty>
      )}
      {coming.length > 0 && <><h2>{t("Coming up")}</h2><ul className="pv-list">{coming.map(item)}</ul></>}
      {past.length > 0 && <><h2>{t("Past")}</h2><ul className="pv-list">{past.map(item)}</ul></>}

      {provider.purchases.length > 0 && (
        <>
          <h2>{t("Featuring you've bought")}</h2>
          <div className="card biz-table">
            <table>
              <thead><tr><th>{t("Event")}</th><th>{t("Bought")}</th><th>{t("Days")}</th><th>{t("Featured until")}</th><th>{t("Paid")}</th></tr></thead>
              <tbody>{provider.purchases.map((b) => <tr key={`${b.on}${b.title}${b.until}`}><td>{b.title}</td><td>{day(b.on)}</td><td>{b.days}</td><td>{day(b.until)}</td><td>{b.amount}</td></tr>)}</tbody>
            </table>
          </div>
          <p className="muted small">{t("Invoices come by email from Paddle, our reseller, who also handles tax.")}</p>
        </>
      )}

      <details className="card">
        <summary>{t("Business details")}</summary>
        <Details name={provider.name} website={provider.website} button={t("Save")} />
      </details>
      <p className="muted small">{t("Featured events are labelled as such to everyone. Featuring changes the order in a city's list, never what the research finds.")}</p>
    </>
  );
}
