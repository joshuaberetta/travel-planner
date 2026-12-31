import { Back } from "@/components/bits";
import { type DjangoForm, Field, Fields, FormErrors, HiddenFields } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

/** One visa, as it says on it. */
export default function Visa({ heading, form, back, delete: remove, passports }: { heading: string; form: DjangoForm; back: string; delete: string; passports?: Record<string, string> }) {
  // Someone else's visa is in their passport: not left at the one of whoever was chosen before.
  const whose = (ev: React.FormEvent<HTMLFormElement>) => {
    const from = ev.target as HTMLSelectElement, name = form.fields.person?.html_name;
    if (!passports || !name || from.name !== name || !(from.value in passports)) return;
    const passport = ev.currentTarget.elements.namedItem(form.fields.passport.html_name);
    if (passport instanceof HTMLSelectElement) passport.value = passports[from.value];
  };
  return (
    <div className="narrow">
      <Back href={back}>{t("Visas")}</Back>
      <h1>{heading}</h1>
      <Form className="card form" onChange={whose}>
        <FormErrors form={form} />
        <HiddenFields form={form} />
        {form.fields.person && <Field field={form.fields.person} />}
        <Field field={form.fields.area} />
        <Field field={form.fields.type} />
        <Field field={form.fields.passport} />
        <Fields form={form} names={["start", "end"]} />
        <Field field={form.fields.entries} />
        <Field field={form.fields.days} />
        <Field field={form.fields.note} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={back}>{t("Cancel")}</a>
        </div>
      </Form>
      {remove && <p><PostButton to={remove} className="link danger" confirm={t("Delete this visa? This can't be undone.")}>{t("Delete")}</PostButton></p>}
    </div>
  );
}
