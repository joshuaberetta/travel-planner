import { useShared } from "@/lib/router";
import { T, t } from "../../../i18n";

export default function Welcome() {
  const { site } = useShared();
  return (
    <div className="narrow">
      <h1><T text="Welcome to {name}" name={site.name} /></h1>
      <p>{t("Three things to get going. Everything is private until you choose otherwise.")}</p>
      <ol className="steps">
        <li><T text="<a>Your name, colour and home base</a>, so stays near home don't count as trips." a={<a href="/profile/" />} /></li>
        <li><T text="<a>Add your first stay</a>: where you'll be and when. Rough dates are fine. Only you see it until you choose “People I let follow me” under “Who sees this”." a={<a href="/stays/new/" />} /></li>
        <li><T text="<a>Follow a friend</a>, or invite one. You'll hear when your plans cross." a={<a href="/people/" />} /></li>
      </ol>
      <p className="muted small"><T text="Two-factor login is on your <a>profile</a>." a={<a href="/profile/" />} /></p>
      <p><a className="button" href="/">{t("Go to my timeline")}</a></p>
    </div>
  );
}
