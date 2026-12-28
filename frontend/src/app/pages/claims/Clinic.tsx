import { Back } from "@/components/bits";
import { t } from "../../../i18n";
import { ItemCard } from "./parts";
import type { Item, Visit } from "./types";

interface Props {
  title: string; visits: Visit[]; whole: Item[]; exclusions: string; desk: string;
  urls: { back: string; self: string; upload: string };
}

/** Before you leave the clinic: what to ask for, large enough to read at a
    desk, with the camera or your photos one tap away. Kept light for a poor connection. */
export default function Clinic({ title, visits, whole, exclusions, desk, urls }: Props) {
  return (
    <div className="narrow claim-clinic">
      <Back href={urls.back}>{title}</Back>
      <h1>{t("Before you leave the clinic")}</h1>
      <section className="card claim-desk" aria-labelledby="desk">
        <h2 id="desk">{t("Show this at the desk")}</h2>
        <p>{desk}</p>
      </section>
      {visits.length === 0 && <p className="empty">{t("Add the visit on the claim first, then come back here.")}</p>}
      {visits.map((v) => (
        <section key={v.id} className="card" aria-label={v.provider}>
          <h2>{v.provider} <span className="muted small">{v.date}</span></h2>
          {v.items.map((i) => <ItemCard key={i.id} item={i} to={urls.self} upload={urls.upload} clinic />)}
          {v.payments.map((p) => (
            <div key={p.id}>
              <h3>{t("Paid {amount} {currency}", { amount: p.shown ?? p.amount, currency: p.currency })}</h3>
              {p.items.map((i) => <ItemCard key={i.id} item={i} to={urls.self} upload={urls.upload} clinic />)}
            </div>
          ))}
          {v.payments.length === 0 && <p className="muted">{t("When you pay, add the payment on the claim: it needs an itemised invoice and a proof of payment.")}</p>}
        </section>
      ))}
      {whole.length > 0 && (
        <section className="card">
          {whole.map((i) => <ItemCard key={i.id} item={i} to={urls.self} upload={urls.upload} clinic />)}
        </section>
      )}
      <p className="muted">{exclusions}</p>
      <p className="muted small">{t("An upload needs a connection. With none, take the photos now and add them later.")}</p>
    </div>
  );
}
