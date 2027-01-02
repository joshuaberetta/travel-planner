import { FirstSteps, type Step } from "@/components/FirstSteps";
import { useShared } from "@/lib/router";
import { T, t } from "../../../i18n";

export default function Welcome({ first_steps }: { first_steps: Step[] }) {
  const { site } = useShared();
  return (
    <div className="narrow">
      <h1><T text="Welcome to {name}" name={site.name} /></h1>
      <p>{t("Everything is private until you choose otherwise.")}</p>
      {first_steps.length > 0 && <FirstSteps steps={first_steps} />}
      <p className="muted small"><T text="Two-factor login is on your <a>profile</a>." a={<a href="/profile/#sign-in" />} /></p>
      <p><a className="button" href="/dashboard/">{t("Go to Home")}</a></p>
    </div>
  );
}
