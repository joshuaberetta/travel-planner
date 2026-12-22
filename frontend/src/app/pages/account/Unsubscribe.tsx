import { Form } from "@/lib/router";
import { T, t } from "../../../i18n";

/** From a link in an email: turn that kind of email off. No sign-in needed. */
export default function Unsubscribe({ done, what }: { done: boolean; what: string }) {
  return (
    <>
      <h1>{t("Unsubscribe")}</h1>
      <div className="card">
        {done ? (
          <p><T text="Done: you won't get {what} any more. You can turn them back on from your profile." what={what} /></p>
        ) : (
          <>
            <p><T text="Stop {what}?" what={what} /></p>
            <Form><button type="submit" className="button"><T text="Stop {what}" what={what} /></button></Form>
          </>
        )}
      </div>
    </>
  );
}
