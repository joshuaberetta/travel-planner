import { Field, Fields, FormErrors, GroupLevels, type DjangoForm, type GroupLevel, HiddenFields, PlacePicker } from "@/components/Form";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Props {
  kind: "stay" | "event";
  heading: string;
  form: DjangoForm;
  groups: GroupLevel[];
  group_levels: [string, string][];
  cancel: string;
}

const MORE = ["category", "status", "visibility", "trip", "no_lodging_needed"];
const hasChoices = (form: DjangoForm, name: string, min: number) => (form.fields[name]?.choices?.length ?? 0) >= min;

/** Add or edit a stay or an event. */
export default function ItemForm({ kind, heading, form, groups, group_levels, cancel }: Props) {
  const f = form.fields;
  const editing = Boolean(f.start_date?.value);
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        {kind === "stay" ? (
          <>
            <Fields form={form} names={["person", "title"]} />
            <PlacePicker form={form} />
            <Fields form={form} names={["start_date", "end_date", "date_precision"]} />
            {hasChoices(form, "companions", 1) && <Field field={f.companions} />}
            {/* The rest have sensible defaults: out of the way for a new stay,
                open when editing or when one of them has an error. */}
            <details className="more-options" open={editing || MORE.some((n) => f[n]?.errors.length)}>
              <summary>{t("More options")}</summary>
              <Fields form={form} names={["category", "status", "visibility"]} />
              {hasChoices(form, "trip", 2) && <Field field={f.trip} />}
              <Field field={f.no_lodging_needed} />
            </details>
          </>
        ) : (
          <>
            <Fields form={form} names={["title", "person"]} />
            <Field field={f.stay} />
            <Fields form={form} names={["start_date", "end_date", "date_precision", "category", "visibility"]} />
            <PlacePicker form={form} label={t("Place (if different from the stay)")} />
            <Field field={f.link} />
            {hasChoices(form, "trip", 2) && <Field field={f.trip} />}
          </>
        )}
        <Field field={f.notes} />
        <GroupLevels groups={groups} levels={group_levels} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
    </>
  );
}
