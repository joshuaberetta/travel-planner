/* A shared list's invite link, opened: its name, whose it is, and a way onto it. */
import { Icon } from "@/components/Icon";
import { Form } from "@/lib/router";
import "../../../styles/bucket.css";
import "../../../styles/group.css";
import { t } from "../../../i18n";

interface Props {
  invitation: { name: string; by: string } | null;
  /** Set for someone who isn't signed in: where to make an account or sign in, coming back here after. */
  guest?: { signup: string; login: string; can_sign_up: boolean } | null;
}

export default function ListJoin({ invitation: i, guest }: Props) {
  if (!i) {
    return (
      <div className="narrow">
        <h1>{t("This link isn't open")}</h1>
        <p className="empty">{t("It may have been turned off. Ask whoever sent it for a new one.")}</p>
      </div>
    );
  }
  return (
    <div className="narrow group-trip">
      <div className="card g-invite">
        <span className="g-invite-mark"><Icon name="star" /></span>
        <p className="muted small">{t("{by} asks you onto a shared list of adventures", { by: i.by })}</p>
        <h1>{i.name}</h1>
        <p className="small muted">{t("Everyone on the list sees its ideas, votes and comments, and your name on what you add. They see nothing else of yours: not your plans, and not your own adventures unless you put one on the list.")}</p>
        {guest ? (
          <>
            <div className="form-actions">
              {guest.can_sign_up && <a className="button" href={guest.signup} data-native>{t("Make a free account to join")}</a>}
              <a className={guest.can_sign_up ? "button secondary" : "button"} href={guest.login} data-native>{t("I have an account")}</a>
            </div>
            <p className="small muted">
              {guest.can_sign_up ? t("It takes a minute, and you'll come straight back here.") : t("Sign in to join the list.")}
            </p>
          </>
        ) : (
          <Form className="bl-inline">
            <button type="submit" name="answer" value="accept" className="button">{t("Join the list")}</button>
            <button type="submit" name="answer" value="decline" className="link muted">{t("No thanks")}</button>
          </Form>
        )}
      </div>
    </div>
  );
}
