import { useState } from "react";
import { Back } from "@/components/bits";
import HealthConsent from "@/components/HealthConsent";
import { type DjangoForm, Field, Fields, FormErrors, HiddenFields } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

/** One dose of one vaccine, as it is on the card. */
export default function Vaccination({ heading, form, back, delete: remove, consent }: { heading: string; form: DjangoForm; back: string; delete: string; consent?: { privacy: string } | null }) {
  const [vaccine, setVaccine] = useState(String(form.fields.vaccine.value ?? ""));
  return (
    <div className="narrow">
      <Back href={back}>{t("Vaccinations")}</Back>
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <div onChange={(e) => { const el = e.target as unknown as HTMLSelectElement; if (el.name === "vaccine") setVaccine(el.value); }}>
          <Field field={form.fields.vaccine} />
        </div>
        {vaccine === "other" && <Field field={form.fields.name} />}
        <Field field={form.fields.date} />
        <Fields form={form} names={["dose", "of"]} />
        <Field field={form.fields.until} />
        <Field field={form.fields.certificate} />
        <Field field={form.fields.note} />
        <HealthConsent consent={consent} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={back}>{t("Cancel")}</a>
        </div>
      </Form>
      {remove && <p><PostButton to={remove} className="link danger" confirm={t("Delete this dose? This can't be undone.")}>{t("Delete")}</PostButton></p>}
    </div>
  );
}
