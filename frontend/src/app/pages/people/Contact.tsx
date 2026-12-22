import { Fields, FormErrors, HiddenFields } from "@/components/Form";
import { Form } from "@/lib/router";
import type { FormData_ } from "@/types";
import { t, T, tn } from "../../../i18n";

interface Props {
  heading: string;
  form: FormData_;
  invite: { url: string; name: string; stays: number } | null;
  cancel: string;
}

/** Add or edit a contact: someone without an account whose plans you keep. */
export default function Contact({ heading, form, invite, cancel }: Props) {
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card narrow form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Fields form={form} names={["name", "colour", "notes"]} grid={false} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
      {invite && (
        <Form action={invite.url} className="card narrow form">
          <h2><T text="Invite {name}" name={invite.name} /></h2>
          <p className="muted small">
            <T text="When they sign up, they get a private copy of the {stays} you noted for them (dates, places and titles, not your notes), and this contact is linked to their account: your stays with them, your notes on them and shared expenses move over. You'll see their plans again once they approve your follow request." stays={tn("{n} stay", "{n} stays", invite.stays)} />
          </p>
          <div className="field">
            <label htmlFor="invite-email">{t("Their email")}</label>
            <input id="invite-email" type="email" name="email" required autoComplete="off" />
          </div>
          <div className="form-actions"><button type="submit" className="button">{t("Send invite")}</button></div>
        </Form>
      )}
    </>
  );
}
