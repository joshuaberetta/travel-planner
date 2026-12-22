import { Form } from "@/lib/router";
import { msg, t, T } from "../../../i18n";

interface Props {
  plan: string;
  paid: boolean;
  complimentary: boolean;
  just_paid: boolean;
  subscription: { status: string; status_label: string; bought_plan: string; ends: string; renews: string; source: string } | null;
}

const STORES: Record<string, string> = { apple: msg("the App Store"), google: "Google Play" };

export default function Billing({ plan, paid, complimentary, just_paid, subscription: sub }: Props) {
  return (
    <div className="narrow">
      <h1>{t("Your plan")}</h1>
      {just_paid && !sub && (
        <div className="card highlight">
          <p><T text="Thanks! Paddle is confirming your payment. This page shows your new plan within a minute; <a>refresh</a>." a={<a href="/billing/" />} /></p>
        </div>
      )}
      {complimentary ? (
        <div className="card"><p><T text="<strong>{plan}</strong>, on the house. Nothing to pay." strong={<strong />} plan={plan} /></p></div>
      ) : sub ? (
        <div className="card">
          <dl className="facts flat">
            <dt>{t("Plan")}</dt><dd>{plan}</dd>
            <dt>{t("Subscription")}</dt><dd>{sub.status_label}</dd>
            {sub.ends ? <><dt>{t("Ends")}</dt><dd>{sub.ends} <span className="muted small"><T text="(cancelled; {bought_plan} until then)" bought_plan={sub.bought_plan} /></span></dd></>
              : sub.renews && <><dt>{t("Renews")}</dt><dd>{sub.renews}</dd></>}
          </dl>
          {sub.status === "past_due" && <p className="error"><T text="The last payment didn't go through. Update your card to keep {bought_plan}." bought_plan={sub.bought_plan} /></p>}
          {sub.source === "paddle" ? (
            <>
              <Form action="/billing/portal/" native><button type="submit" className="button secondary">{t("Manage subscription")}</button></Form>
              <p className="muted small">
                <T text="Change plan or card, switch between monthly and yearly, see invoices, or cancel, on Paddle's secure page. Cancelling keeps {bought_plan} until the end of the period you paid for." bought_plan={sub.bought_plan} />
              </p>
            </>
          ) : (
            <p className="muted small"><T text="You subscribed through {store}: change or cancel it in your subscriptions there." store={t(STORES[sub.source] ?? msg("an app store"))} /></p>
          )}
          {!paid && <p><a href="/pricing/">{t("See the plans")}</a></p>}
        </div>
      ) : (
        <div className="card"><p><strong>{t("Free.")}</strong> <a href="/pricing/">{t("See what Plus and Max add")}</a>.</p></div>
      )}
    </div>
  );
}
