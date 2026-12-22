import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Props { name: string; to_name: string; status: "asked" | "yes" | "stopped"; answered: boolean }

/** From the link in a travel-day note, or in the question before the first
    one: say yes, or stop. The person answering has no account. */
export default function TravelNotes({ name, to_name, status, answered }: Props) {
  const yes = status === "yes";
  return (
    <>
      <h1>{t("Travel-day notes")}</h1>
      <div className="card">
        <p>{t("Hi {name},", { name: to_name })}</p>
        {status === "asked" && (
          <p>{t("{name} would like you to get a short email when they set off on a journey and when they've arrived. Nothing else is sent, and you don't need an account.", { name })}</p>
        )}
        {yes && <p>{answered ? t("Done: you'll get {name}'s travel-day notes.", { name }) : t("You get {name}'s travel-day notes: a short email when they set off and when they've arrived.", { name })}</p>}
        {status === "stopped" && <p>{answered ? t("Done: you won't get {name}'s travel-day notes.", { name }) : t("You don't get {name}'s travel-day notes.", { name })}</p>}
        <div className="form-actions">
          {!yes && <Form><input type="hidden" name="do" value="yes" /><button type="submit" className="button">{t("Yes, send them")}</button></Form>}
          {status !== "stopped" && <Form><input type="hidden" name="do" value="stop" /><button type="submit" className="button secondary">{yes ? t("Stop these notes") : t("No thanks")}</button></Form>}
        </div>
      </div>
    </>
  );
}
