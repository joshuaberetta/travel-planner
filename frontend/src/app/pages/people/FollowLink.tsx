/* Someone's follow link, opened: whose it is, and a way to ask to follow them. */
import { Form } from "@/lib/router";
import "../../../styles/group.css";
import "../../../styles/share.css";
import { t } from "../../../i18n";

interface Props {
  who: { name: string; colour: string } | null;
  /** "" before asking, then "requested" until they say yes, then "approved". */
  state?: "" | "requested" | "approved";
  /** Set for someone who isn't signed in: where to make an account or sign in, coming back here after. */
  guest?: { signup: string; login: string; can_sign_up: boolean } | null;
  urls?: { people: string; home: string };
}

export default function FollowLink({ who, state, guest, urls }: Props) {
  if (!who) {
    return (
      <div className="narrow">
        <h1>{t("This link isn't open")}</h1>
        <p className="empty">{t("It may have been turned off. Ask whoever posted it for a new one.")}</p>
      </div>
    );
  }
  const name = who.name;
  return (
    <div className="narrow group-trip">
      <div className="card g-invite">
        <span className="follow-who" style={{ borderColor: who.colour }} aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
        <h1>{t("Follow {name}'s travels", { name })}</h1>
        {state === "approved" ? (
          <>
            <p>{t("You follow {name}. Their plans are on your timeline, as much as they chose to show you.", { name })}</p>
            <div className="form-actions"><a className="button" href={urls?.home}>{t("Open my timeline")}</a></div>
          </>
        ) : state === "requested" ? (
          <>
            <p>{t("Asked. {name} gets an email, and chooses what you see. You'll hear when they say yes.", { name })}</p>
            <div className="form-actions"><a className="button secondary" href={urls?.people}>{t("People")}</a></div>
          </>
        ) : (
          <>
            <p className="muted">{t("{name} keeps their trips on Vagemo. Ask to follow them, and once they say yes you see where they are and where they're going next, as much as they choose to show you.", { name })}</p>
            <p className="small muted">{t("You can be told when they reach a new country, or when the two of you end up near each other. Following shows them nothing of yours.")}</p>
            {guest ? (
              <>
                <div className="form-actions">
                  {guest.can_sign_up && <a className="button" href={guest.signup} data-native>{t("Make a free account to follow")}</a>}
                  <a className={guest.can_sign_up ? "button secondary" : "button"} href={guest.login} data-native>{t("I have an account")}</a>
                </div>
                <p className="small muted">{guest.can_sign_up ? t("It takes a minute, and you'll come straight back here.") : t("Sign in to ask to follow.")}</p>
              </>
            ) : (
              <Form><div className="form-actions"><button type="submit" className="button">{t("Ask to follow {name}", { name })}</button></div></Form>
            )}
          </>
        )}
      </div>
    </div>
  );
}
