import { useState } from "react";
import { When } from "@/components/When";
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
  /** Nobody follows the person yet: no words about the level they chose. */
  no_followers?: boolean;
}

const MORE = ["category", "status", "trip", "no_lodging_needed"];
const hasChoices = (form: DjangoForm, name: string, min: number) => (form.fields[name]?.choices?.length ?? 0) >= min;

/** Add or edit a stay or an event. */
export default function ItemForm({ kind, heading, form, groups, group_levels, cancel, no_followers }: Props) {
  const f = form.fields;
  const editing = Boolean(f.start_date?.value);
  const [who, setWho] = useState(String(f.person?.value ?? ""));
  const [stay, setStay] = useState(String(f.stay?.value ?? ""));
  const [seen, setSeen] = useState(String(f.visibility?.value ?? ""));
  const others = (f.companions?.choices ?? []).filter(([id]) => id !== who);
  // Nobody else to choose: no question to ask.
  const names = hasChoices(form, "person", 2);
  const whoSees = (
    <div onChange={(ev) => setSeen((ev.target as unknown as HTMLSelectElement).value)}><Field field={no_followers ? { ...f.visibility, choices: f.visibility.choices?.map(([v, label]) => [v, v === "friends" ? t("People I let follow me") : v === "people" ? t("Only the people on it") : label]) } : f.visibility} label={t("Who sees this")}>
      {no_followers ? t("Nobody follows you yet, so nobody else can see it until you let someone.")
        : seen === "people" ? t("Only those you choose as going with you, if you let them follow you. Nobody else sees anything of it. A contact without an account sees nothing.") : undefined}
    </Field></div>
  );
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        {kind === "stay" ? (
          <>
            <div onChange={(ev) => { const el = ev.target as unknown as HTMLSelectElement; if (el.name === f.person?.html_name) setWho(el.value); }}>
              {names ? <Fields form={form} names={["person", "title"]} /> : <><Field field={{ ...f.person, type: "hidden" }} /><Field field={f.title} /></>}
            </div>
            <PlacePicker form={form} />
            <When form={form} />
            {/* On the form itself: a stay starts as yours alone, and following each
                other shows nothing until this says otherwise. */}
            {whoSees}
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
            <div onChange={(ev) => { const el = ev.target as unknown as HTMLSelectElement; if (el.name === f.person?.html_name) setWho(el.value); }}>
              {names ? <Fields form={form} names={["title", "person"]} /> : <><Field field={{ ...f.person, type: "hidden" }} /><Field field={f.title} /></>}
            </div>
            <div onChange={(ev) => setStay((ev.target as unknown as HTMLSelectElement).value)}><Field field={f.stay} /></div>
            <When form={form} />
            <Field field={f.category} />
            {/* Inside a stay the stay decides who sees it: no choice to offer here. */}
            {stay ? <Field field={{ ...f.visibility, type: "hidden" }} /> : whoSees}
            <PlacePicker form={form} label={t("Place (if different from the stay)")} />
            <Field field={f.link} />
            {/* It goes with its stay's people and trip too. */}
            {!stay && others.length > 0 && <Field key={who} field={{ ...f.companions!, choices: others }} />}
            {hasChoices(form, "trip", 2) && (stay ? <Field field={{ ...f.trip, type: "hidden" }} /> : <Field field={f.trip} />)}
          </>
        )}
        <Field field={f.notes} />
        <GroupLevels groups={groups} levels={group_levels} peopleOnly={!stay && seen === "people"} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
    </>
  );
}
