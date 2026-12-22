import { Field, FormErrors } from "@/components/Form";
import { Form } from "@/lib/router";
import type { FormData_ } from "@/types";

export default function Delete({ form, subscription }: { form: FormData_; subscription: string }) {
  return (
    <div className="narrow">
      <h1>Delete your account</h1>
      {subscription ? (
        <div className="card highlight">
          <p>You have a subscription ({subscription}). Cancel it first, so you aren't charged again:</p>
          <Form action="/billing/portal/" native><button type="submit" className="button secondary">Manage subscription</button></Form>
          <p className="muted small">Once it shows as cancelled you can delete the account here.</p>
        </div>
      ) : (
        <>
          <p>
            This deletes your account and everything in it straight away: stays, events, trips, bookings, money, contacts,
            people you know, follows and groups. People who followed you stop seeing your plans. It can't be undone.
          </p>
          <p className="muted small">Want a copy first? <a href="/profile/">Download everything</a> from your profile.</p>
          <Form className="card form" native>
            <FormErrors form={form} />
            <Field field={form.fields.username} />
            <div className="form-actions">
              <button type="submit" className="button danger">Delete my account</button>
              <a href="/profile/">Cancel</a>
            </div>
          </Form>
        </>
      )}
    </div>
  );
}
