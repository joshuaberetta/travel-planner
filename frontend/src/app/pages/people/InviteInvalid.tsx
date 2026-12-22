import { T, t } from "../../../i18n";
export default function InviteInvalid() {
  return (
    <>
      <h1>{t("This invite link doesn't work")}</h1>
      <div className="card">
        <p>{t("It may have been used already, cancelled, or it's more than 14 days old.")}</p>
        <p><T text="Ask the person who invited you to send a new one. If you already have an account, <a>sign in</a>." a={<a href="/accounts/login/" />} /></p>
      </div>
    </>
  );
}
