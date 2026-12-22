import { Back } from "@/components/bits";
import { type DjangoForm, Field, Fields, FormErrors, HiddenFields } from "@/components/Form";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

export default function DecisionForm({ heading, form, cancel }: { heading: string; form: DjangoForm; cancel: string }) {
  return (
    <div className="decide">
      <Back href={cancel}>{t("Back")}</Back>
      <h1>{heading}</h1>
      <p className="lede">{t("A stretch of time you haven't settled. Nothing here shows to anyone else, or on your calendar, until you choose an option.")}</p>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Field field={form.fields.title} />
        <Fields form={form} names={["start_date", "end_date", "nights"]} />
        <h2 className="form-part">{t("Hard limits")}</h2>
        <Fields form={form} names={["budget", "budget_currency", "max_flight_hours"]} />
        <Field field={form.fields.notes} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
    </div>
  );
}
