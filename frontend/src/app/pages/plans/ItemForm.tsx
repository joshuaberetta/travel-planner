import { useState } from "react";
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

const MORE = ["category", "status", "trip", "no_lodging_needed"];
const hasChoices = (form: DjangoForm, name: string, min: number) => (form.fields[name]?.choices?.length ?? 0) >= min;

/** Add or edit a stay or an event. */
export default function ItemForm({ kind, heading, form, groups, group_levels, cancel }: Props) {
  const f = form.fields;
  const editing = Boolean(f.start_date?.value);
  const [who, setWho] = useState(String(f.person?.value ?? ""));
  const [stay, setStay] = useState(String(f.stay?.value ?? ""));
  const others = (f.companions?.choices ?? []).filter(([id]) => id !== who);
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        {kind === "stay" ? (
          <>
            <div onChange={(ev) => { const el = ev.target as unknown as HTMLSelectElement; if (el.name === f.person?.html_name) setWho(el.value); }}>
              <Fields form={form} names={["person", "title"]} />
            </div>
            <PlacePicker form={form} />
            <Fields form={form} names={["start_date", "end_date", "date_precision"]} />
            {/* On the form itself: a stay starts as yours alone, and following each
                other shows nothing until this says otherwise. */}
            <Field field={f.visibility} label={t("Who sees this")} />
            {/* Whoever the stay is for is on it already: only the others can come along. */}
            {others.length > 0 && <Field key={who} field={{ ...f.companions, choices: others }} />}
            {/* The rest have sensible defaults: out of the way for a new stay,
                open when editing or when one of them has an error. */}
            <details className="more-options" open={editing || MORE.some((n) => f[n]?.errors.length)}>
              <summary>{t("More options")}</summary>
              <Fields form={form} names={["category", "status"]} />
              {hasChoices(form, "trip", 2) && <Field field={f.trip} />}
              <Field field={f.no_lodging_needed} />
            </details>
          </>
        ) : (
          <>
            <Fields form={form} names={["title", "person"]} />
            <div onChange={(ev) => setStay((ev.target as unknown as HTMLSelectElement).value)}><Field field={f.stay} /></div>
            <Fields form={form} names={["start_date", "end_date", "date_precision", "category"]} />
            {/* Inside a stay the stay decides who sees it: no choice to offer here. */}
            {stay ? <Field field={{ ...f.visibility, type: "hidden" }} /> : <Field field={f.visibility} label={t("Who sees this")} />}
            <PlacePicker form={form} label={t("Place (if different from the stay)")} />
            <Field field={f.link} />
            {/* It goes with its stay's trip too. */}
            {hasChoices(form, "trip", 2) && (stay ? <Field field={{ ...f.trip, type: "hidden" }} /> : <Field field={f.trip} />)}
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
