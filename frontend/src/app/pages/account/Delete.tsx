import { Field, FormErrors } from "@/components/Form";
import { Form } from "@/lib/router";
import type { FormData_ } from "@/types";
import { T, t } from "../../../i18n";

export default function Delete({ form, subscription }: { form: FormData_; subscription: string }) {
  return (
    <div className="narrow">
      <h1>{t("Delete your account")}</h1>
      {subscription ? (
        <div className="card highlight">
          <p><T text="You have a subscription ({subscription}). Cancel it first, so you aren't charged again:" subscription={subscription} /></p>
          <Form action="/billing/portal/" native><button type="submit" className="button secondary">{t("Manage subscription")}</button></Form>
          <p className="muted small">{t("Once it shows as cancelled you can delete the account here.")}</p>
        </div>
      ) : (
        <>
          <p>
            {t("This deletes your account and everything in it straight away: stays, events, trips, bookings, money, contacts, people you know, follows and groups. People who followed you stop seeing your plans. It can't be undone.")}
            {" "}{t("Costs you paid or shared in a pot or group trip stay with the others there, so what they owe each other doesn't change; your name is taken off them.")}
            {" "}{t("A group trip or pot you organise passes to a co-organiser if it has one, otherwise to whoever joined first.")}
            {" "}{t("Shared lists of adventures that you own are deleted for everyone on them, with their ideas, votes and comments. On other people's lists, what you added goes.")}
          </p>
          <p className="muted small"><T text="Want a copy first? <a>Download everything</a> from your profile." a={<a href="/profile/" />} /></p>
          <Form className="card form" native>
            <FormErrors form={form} />
            <Field field={form.fields.username} />
            <div className="form-actions">
              <button type="submit" className="button danger">{t("Delete my account")}</button>
              <a href="/profile/">{t("Cancel")}</a>
            </div>
          </Form>
        </>
      )}
    </div>
  );
}
