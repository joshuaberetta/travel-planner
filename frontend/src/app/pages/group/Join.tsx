/* An invitation to a group trip. Until it's accepted, this is all there is to see. */
import { Icon } from "@/components/Icon";
import { Form } from "@/lib/router";
import "../../../styles/group.css";
import { t, tn } from "../../../i18n";

interface Props {
  invitation: { trip: string; by: string; role: string; role_label: string; members: number; sees: string[]; assistant: boolean; pot?: boolean } | null;
  /** Set for someone who isn't signed in: where to make an account or sign in, coming back here after. */
  guest?: { signup: string; login: string; can_sign_up: boolean } | null;
}

export default function Join({ invitation: i, guest }: Props) {
  if (!i) {
    return (
      <div className="narrow">
        <h1>{t("This invitation isn't open")}</h1>
        <p className="empty">{t("It may have been used already, withdrawn, or sent to another account. Ask whoever invited you for a new one.")}</p>
        <p><a href="/trips/">{t("Your trips")}</a></p>
      </div>
    );
  }
  return (
    <div className="narrow group-trip">
      <div className="card g-invite">
        <span className="g-invite-mark"><Icon name="people" /></span>
        <h1>{i.by ? t("{by} invited you to “{trip}”", { by: i.by, trip: i.trip }) : t("You're invited to “{trip}”", { trip: i.trip })}</h1>
        <p className="muted">
          {i.pot ? t("A shared pot: one list of what you spend together, split as you go.")
            : i.role === "viewer" ? t("As view-only: you can follow along, not change things.") : t("As a member: you can add to the route, tasks, ideas and the feed.")}{" "}
          {i.pot ? tn("{n} person is in it so far.", "{n} people are in it so far.", i.members) : tn("{n} person is on it so far.", "{n} people are on it so far.", i.members)}
        </p>
        <h2>{i.pot ? t("In the pot you'll see") : t("On the trip you'll see")}</h2>
        <ul>{i.sees.map((s) => <li key={s}>{s}</li>)}</ul>
        <p className="small muted">
          {i.pot ? t("Joining shares nothing from your own account: your own budget, spending and bookings stay private. The others see your name and what you add to the pot. You can leave whenever you like.")
            : t("Joining shares nothing from your own account. The others see your name, what you add to the trip, and bookings or a budget only if you choose to show them. You can leave whenever you like.")}
        </p>
        {guest ? (
          <>
            <div className="form-actions">
              {guest.can_sign_up && <a className="button" href={guest.signup} data-native>{t("Make a free account to join")}</a>}
              <a className={guest.can_sign_up ? "button secondary" : "button"} href={guest.login} data-native>{t("I have an account")}</a>
            </div>
            <p className="small muted">
              {guest.can_sign_up
                ? t("It takes a minute. You'll come straight back here to join, and the account is yours to keep: a timeline and map of your own trips, and a heads-up when friends are in the same place.")
                : t("Sign in with the account this was sent to.")}
            </p>
          </>
        ) : (
          <Form>
            {i.assistant && (
              <label className="g-consent small">
                <input type="checkbox" name="assistant_ok" value="1" />{" "}
                <span>{t("This trip has an assistant that members call by writing @Vee in the feed. Tick this to let it read what you write there when it is called; you can change it later under “Your part”. Left unticked, nothing you write is sent to it.")}</span>
              </label>
            )}
            <div className="form-actions">
              <button type="submit" name="answer" value="accept" className="button">{i.pot ? t("Join the pot") : t("Join the trip")}</button>
              <button type="submit" name="answer" value="decline" className="link muted">{t("No thanks")}</button>
            </div>
          </Form>
        )}
      </div>
    </div>
  );
}
