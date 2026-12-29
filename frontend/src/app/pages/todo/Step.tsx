import { Back } from "@/components/bits";
import { type DjangoForm, Field, Fields, FormErrors, HiddenFields } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

/** One of your own steps before a trip: what, by when, and for which trip. */
export default function Step({ heading, form, next, delete: remove, list }: { heading: string; form: DjangoForm; next: string; delete: string; list: string }) {
  return (
    <div className="narrow">
      <Back href={next}>{t("Back")}</Back>
      <h1>{heading}</h1>
      <p className="lede">{t("A step of your own, like booking a flight by a certain day. Only you see it.")}</p>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <input type="hidden" name="next" value={next} />
        <Field field={form.fields.title} />
        <Fields form={form} names={["due", "where"]} />
        <Field field={form.fields.detail} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={next}>{t("Cancel")}</a>
        </div>
      </Form>
      {remove && <p><PostButton to={remove} data={{ next: list }} className="link danger" confirm={t("Delete this step?")}>{t("Delete")}</PostButton></p>}
    </div>
  );
}
