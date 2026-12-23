import { Field, Fields, FormErrors, HiddenFields, PlacePicker, type DjangoForm } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";
import { t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Props { heading: string; form: DjangoForm; audience: number; cancel: string }

export default function AdventureForm({ heading, form, audience, cancel }: Props) {
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form bl-form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Field field={form.fields.title} />
        <PlacePicker form={form} label={t("Where (a country or region is fine)")} />
        <Field field={form.fields.notes} />
        <Field field={form.fields.months} />
        <Fields form={form} names={["days", "year"]} />
        <Field field={form.fields.link} />
        <Field field={form.fields.openness}>
          {t("Open to friends means the people you let follow you at Location level or above.")}{" "}
          {audience === 0 ? t("Nobody is at that level yet.") : tn("That is {n} person now.", "That is {n} people now.", audience)}{" "}
          {t("They see what's written here and who would join, never your plans.")}
        </Field>
        <Field field={form.fields.community} />
        <FormActions cancel={cancel} />
      </Form>
    </div>
  );
}
