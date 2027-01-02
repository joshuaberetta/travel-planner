import { T, t } from "../../../i18n";

export default function InviteInvalid({ used, signed_in, days }: { used: boolean; signed_in: boolean; days: number }) {
  return (
    <>
      <h1>{used ? t("This invitation has been used") : t("This invite link doesn't work")}</h1>
      <div className="card">
        <p>{used
          ? t("Someone has already joined with it. Each invitation works once.")
          : <T text="It may have been replaced by a newer one or cancelled, or it's more than {days} days old." days={days} />}</p>
        {signed_in
          ? <p>{t("You're signed in, so you don't need it.")} <a href="/">{t("Go to my timeline")}</a></p>
          : <p>{used
              ? <T text="If that was you, <a>sign in</a>. If not, ask the person who invited you to send a new one." a={<a href="/accounts/login/" />} />
              : <T text="Ask the person who invited you to send a new one. If you already have an account, <a>sign in</a>." a={<a href="/accounts/login/" />} />}</p>}
      </div>
    </>
  );
}
