import { Field, Fields, FormErrors, HiddenFields, PlacePicker, type DjangoForm } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { useRef } from "react";
import { Form } from "@/lib/router";
import { t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Props { heading: string; form: DjangoForm; audience: number; my_tags: string[]; cancel: string }

const parts = (text: string) => text.split(",").map((s) => s.trim()).filter(Boolean);

export default function AdventureForm({ heading, form, audience, my_tags, cancel }: Props) {
  const tags = useRef<HTMLDivElement>(null);
  // A tag used before, put in the field or taken out of it again.
  const toggle = (tag: string) => {
    const input = tags.current?.querySelector<HTMLInputElement>('input[name="tags"]');
    if (!input) return;
    const now = parts(input.value);
    const has = now.some((g) => g.toLowerCase() === tag.toLowerCase());
    input.value = (has ? now.filter((g) => g.toLowerCase() !== tag.toLowerCase()) : [...now, tag]).join(", ");
    input.focus();
  };
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form bl-form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Field field={form.fields.title} />
        <PlacePicker form={form} label={t("Where (the first place, if there are several)")} />
        <Field field={form.fields.more_places} />
        <Field field={form.fields.region} />
        <Field field={form.fields.notes} />
        <Field field={form.fields.months} />
        <Field field={form.fields.season} />
        <Fields form={form} names={["days", "days_max"]} />
        <Field field={form.fields.year} />
        <Field field={form.fields.size} />
        <div ref={tags}>
          <Field field={form.fields.tags} />
          {my_tags.length > 0 && (
            <p className="bl-meta bl-suggest">
              <span className="muted small">{t("Used before:")}</span>
              {my_tags.slice(0, 24).map((g) => <button key={g} type="button" className="bl-tag" onClick={() => toggle(g)}>{g}</button>)}
            </p>
          )}
        </div>
        <Field field={form.fields.link} />
        <Field field={form.fields.openness}>
          {t("Open to friends means the people you let follow you at Location level or above.")}{" "}
          {audience === 0 ? t("Nobody is at that level yet.") : tn("That is {n} person now.", "That is {n} people now.", audience)}{" "}
          {t("They see what's written here and who would join, never your plans.")}
        </Field>
        <FormActions cancel={cancel} />
      </Form>
    </div>
  );
}
