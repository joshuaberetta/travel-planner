/* An adventure's invite link, opened: what it is, who is asking, and a way to say you'd join. */
import { Months } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { Form } from "@/lib/router";
import "../../../styles/bucket.css";
import "../../../styles/group.css";
import { t, tn } from "../../../i18n";

interface Props {
  invitation: { title: string; by: string; place: string; months: number[]; days: number | null; people: number } | null;
  /** Set for someone who isn't signed in: where to make an account or sign in, coming back here after. */
  guest?: { signup: string; login: string; can_sign_up: boolean } | null;
}

export default function Join({ invitation: i, guest }: Props) {
  if (!i) {
    return (
      <div className="narrow">
        <h1>{t("This link isn't open")}</h1>
        <p className="empty">{t("It may have been turned off, or the adventure is done. Ask whoever sent it for a new one.")}</p>
      </div>
    );
  }
  return (
    <div className="narrow group-trip">
      <div className="card g-invite">
        <span className="g-invite-mark"><Icon name="star" /></span>
        <p className="muted small">{t("{by} asks: would you join?", { by: i.by })}</p>
        <h1>{i.title}</h1>
        <p className="bl-meta">
          {i.place && <span><Icon name="pin" />{i.place}</span>}
          {i.days && <span>{tn("about {n} day", "about {n} days", i.days)}</span>}
        </p>
        {i.months.length > 0 && <Months months={i.months} />}
        {i.people > 0 && <p className="muted">{tn("{n} person would join so far.", "{n} people would join so far.", i.people)}</p>}
        <p className="small muted">
          {t("It's an idea for someday, with no dates yet. Saying you'd join books nothing and promises nothing: {by} hears that you're in, and you see the adventure and who else would come. Nothing from your own account is shared.", { by: i.by })}
        </p>
        {guest ? (
          <>
            <div className="form-actions">
              {guest.can_sign_up && <a className="button" href={guest.signup} data-native>{t("Make a free account to join")}</a>}
              <a className={guest.can_sign_up ? "button secondary" : "button"} href={guest.login} data-native>{t("I have an account")}</a>
            </div>
            <p className="small muted">
              {guest.can_sign_up ? t("It takes a minute, and you'll come straight back here.") : t("Sign in to say you'd join.")}
            </p>
          </>
        ) : (
          <Form className="bl-inline">
            <label>{t("A line for {name} (optional)", { name: i.by })}<input name="note" maxLength={200} placeholder={t("Only after June")} /></label>
            <button type="submit" name="answer" value="accept" className="button">{t("I'd join")}</button>
            <button type="submit" name="answer" value="decline" className="link muted">{t("Not this one")}</button>
          </Form>
        )}
      </div>
    </div>
  );
}
