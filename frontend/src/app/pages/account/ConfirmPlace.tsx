import { Form } from "@/lib/router";
import { T, t } from "../../../i18n";

/** From the link in the waiting list's email: confirm with one button. No sign-in needed. */
export default function ConfirmPlace({ done, email, home }: { done: boolean; email: string; home: string }) {
  return done ? (
    <>
      <h1>{t("You're on the list")}</h1>
      <div className="card">
        <p>{t("Thank you. We'll write as soon as sign-up opens. Until then, look out for a short note each week: three places at their best in the weeks ahead, and why.")}</p>
        {home && <p><a href={home}>{t("See what Vagemo does")}</a></p>}
      </div>
    </>
  ) : (
    <>
      <h1>{t("Confirm your place on the waiting list")}</h1>
      <div className="card">
        <p><T text="We'll write to <b>{email}</b> when sign-up opens, and once a week with three places at their best in the weeks ahead." email={email} b={<b />} /></p>
        <Form><button type="submit" className="button">{t("Confirm")}</button></Form>
      </div>
    </>
  );
}
