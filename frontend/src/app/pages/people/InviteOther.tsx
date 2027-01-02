import { Form, PostButton } from "@/lib/router";
import { T, t } from "../../../i18n";

/* An invitation opened by someone signed in, sent to an address that isn't
   theirs. It works once, so it isn't used up before they say so. */
export default function InviteOther({ email, username, by, here, sign_out }: { email: string; username: string; by: string | null; here: string; sign_out: string }) {
  return (
    <>
      <h1>{t("Whose invitation is this?")}</h1>
      <div className="card">
        <p><T text="It was sent to {email}, and you're signed in as {username}." email={<strong>{email}</strong>} username={<strong>{username}</strong>} /></p>
        {by === null
          ? <p>{t("It is for making a new account. You have one already, so you can leave it.")}</p>
          : <p><T text="If it's meant for you, use it here: {name} asks to follow you, and you choose what they see." name={by} /></p>}
        <div className="form-actions">
          {by !== null && <PostButton to={here} className="button">{t("Use it with this account")}</PostButton>}
          {/* Sign-up is a page of its own, outside this app's router. */}
          <Form action={sign_out} native>
            <input type="hidden" name="next" value={here} />
            <button type="submit" className="button secondary">{t("Sign out and make a new account")}</button>
          </Form>
          <a href="/">{t("Leave it")}</a>
        </div>
      </div>
    </>
  );
}
