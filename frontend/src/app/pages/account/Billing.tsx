import { Form } from "@/lib/router";

interface Props {
  plan: string;
  paid: boolean;
  complimentary: boolean;
  just_paid: boolean;
  subscription: { status: string; status_label: string; bought_plan: string; ends: string; renews: string; source: string } | null;
}

const STORES: Record<string, string> = { apple: "the App Store", google: "Google Play" };

export default function Billing({ plan, paid, complimentary, just_paid, subscription: sub }: Props) {
  return (
    <div className="narrow">
      <h1>Your plan</h1>
      {just_paid && !sub && (
        <div className="card highlight">
          <p>Thanks! Paddle is confirming your payment. This page shows your new plan within a minute; <a href="/billing/">refresh</a>.</p>
        </div>
      )}
      {complimentary ? (
        <div className="card"><p><strong>{plan}</strong>, on the house. Nothing to pay.</p></div>
      ) : sub ? (
        <div className="card">
          <dl className="facts flat">
            <dt>Plan</dt><dd>{plan}</dd>
            <dt>Subscription</dt><dd>{sub.status_label}</dd>
            {sub.ends ? <><dt>Ends</dt><dd>{sub.ends} <span className="muted small">(cancelled; {sub.bought_plan} until then)</span></dd></>
              : sub.renews && <><dt>Renews</dt><dd>{sub.renews}</dd></>}
          </dl>
          {sub.status === "past_due" && <p className="error">The last payment didn't go through. Update your card to keep {sub.bought_plan}.</p>}
          {sub.source === "paddle" ? (
            <>
              <Form action="/billing/portal/" native><button type="submit" className="button secondary">Manage subscription</button></Form>
              <p className="muted small">
                Change plan or card, switch between monthly and yearly, see invoices, or cancel, on Paddle's secure page.
                Cancelling keeps {sub.bought_plan} until the end of the period you paid for.
              </p>
            </>
          ) : (
            <p className="muted small">You subscribed through {STORES[sub.source] ?? "an app store"}: change or cancel it in your subscriptions there.</p>
          )}
          {!paid && <p><a href="/pricing/">See the plans</a></p>}
        </div>
      ) : (
        <div className="card"><p><strong>Free.</strong> <a href="/pricing/">See what Plus and Max add</a>.</p></div>
      )}
    </div>
  );
}
