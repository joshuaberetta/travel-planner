import { Fields, FormErrors, HiddenFields } from "@/components/Form";
import { plural } from "@/components/bits";
import { Form } from "@/lib/router";
import type { FormData_ } from "@/types";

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
          <button type="submit" className="button">Save</button>
          <a href={cancel}>Cancel</a>
        </div>
      </Form>
      {invite && (
        <Form action={invite.url} className="card narrow form">
          <h2>Invite {invite.name}</h2>
          <p className="muted small">
            When they sign up, they get a private copy of the {plural(invite.stays, "stay")} you noted for them (dates,
            places and titles, not your notes), and this contact is linked to their account: your stays with them, your
            notes on them and shared expenses move over. You'll see their plans again once they approve your follow request.
          </p>
          <div className="field">
            <label htmlFor="invite-email">Their email</label>
            <input id="invite-email" type="email" name="email" required autoComplete="off" />
          </div>
          <div className="form-actions"><button type="submit" className="button">Send invite</button></div>
        </Form>
      )}
    </>
  );
}
