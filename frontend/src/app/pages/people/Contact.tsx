import { Fields, FormErrors, HiddenFields } from "@/components/Form";
import { Form } from "@/lib/router";
import type { FormData_ } from "@/types";
import { useState } from "react";
import { t, T, tn } from "../../../i18n";

interface Props {
  heading: string;
  form: FormData_;
  invite: { url: string; name: string; stays: number } | null;
  linked: { url: string; name: string; account: string; share: string; /** Of the plans noted for them: how many this account was offered a copy of, and how many not. */ offered: number; to_offer: number; choices: { id: number; name: string; /** Plans that open to them with the link itself. */ opens: number }[] } | null;
  cancel: string;
}

/** Add or edit a contact: someone without an account whose plans you keep. */
export default function Contact({ heading, form, invite, linked, cancel }: Props) {
  const [person, setPerson] = useState("");
  const opens = linked?.choices.find((c) => String(c.id) === person)?.opens ?? 0;
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card narrow form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Fields form={form} names={["name", "colour", "notes", "nationalities"]} grid={false} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
      {linked && linked.account && (
        <div className="card narrow form">
          <h2><T text="Linked to {account}'s account" account={linked.account} /></h2>
          <p className="muted small">
            {t("This is your private record of them: your notes, where they are based, and stays they told you about. Only you see it. They are not shown any of it, or that it exists. What they enter themselves reaches you through following, at the level they choose.")}
          </p>
          <p className="small"><a href={linked.share}>{t("Choose which plans to share with them")}</a></p>
          {linked.offered > 0 && (
            <p className="muted small">{tn("You offered them a copy of {n} plan you noted. They keep or discard it.", "You offered them a copy of {n} plans you noted. They keep or discard each one.", linked.offered)}</p>
          )}
          {linked.to_offer > 0 && (
              <Form action={linked.url}>
                <input type="hidden" name="action" value="share" />
                <p className="small">{linked.offered > 0
                  ? tn("They haven't been offered {n} plan you noted since. Dates, places and titles only, never your notes. It waits in their account for them to keep or discard.", "They haven't been offered {n} plans you noted since. Dates, places and titles only, never your notes. They wait in their account for them to keep or discard.", linked.to_offer)
                  : tn("Optional: offer them a copy of the {n} plan you noted. Dates, places and titles only, never your notes. It waits in their account for them to keep or discard.", "Optional: offer them a copy of the {n} plans you noted. Dates, places and titles only, never your notes. They wait in their account for them to keep or discard.", linked.to_offer)}</p>
                <div className="form-actions"><button type="submit" className="button secondary">{t("Give them a copy")}</button></div>
              </Form>
            )}
          <Form action={linked.url}>
            <input type="hidden" name="action" value="unlink" />
            <div className="form-actions"><button type="submit" className="link">{t("Unlink")}</button></div>
          </Form>
        </div>
      )}
      {linked && !linked.account && linked.choices.length > 0 && (
        <Form action={linked.url} className="card narrow form">
          <h2>{t("Link to an account")}</h2>
          <p className="muted small">
            {t("If they already use the app and you follow them, link this contact to their account. Nothing you keep here is shown to them: it stays your private record. You then choose which plans to share with them.")}
          </p>
          <input type="hidden" name="action" value="link" />
          <div className="field">
            <label htmlFor="link-person">{t("Their account")}</label>
            <select id="link-person" name="person" required value={person} onChange={(ev) => setPerson(ev.target.value)}>
              <option value="">{t("Choose…")}</option>
              {linked.choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </div>
          {opens > 0 && <p className="small" role="status">{tn("{n} plan with them opens straight away: it is set to “Only the people on it”.", "{n} plans with them open straight away: they are set to “Only the people on it”.", opens)}</p>}
          <div className="form-actions"><button type="submit" className="button secondary" disabled={!person}>{t("Link")}</button></div>
        </Form>
      )}
      {invite && (
        <Form action={invite.url} className="card narrow form">
          <h2><T text="Invite {name}" name={invite.name} /></h2>
          <p className="muted small">
            {t("When they sign up, this contact is linked to their account and you ask to follow them. Everything you keep here stays private to you: they are not shown your notes, the stays you noted, or that you kept any. You can give them a copy of those stays later if you choose.")}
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
