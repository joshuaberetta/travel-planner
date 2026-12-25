import { type DjangoForm, Field, Fields, FormErrors, HiddenFields, PlacePicker } from "@/components/Form";
import { Back, Dot, type PersonRef } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import type { FormData_ } from "@/types";
import { t } from "../../../i18n";

interface Props {
  person: PersonRef;
  form: FormData_;
  place_form: DjangoForm;
  places: { id: number; label: string; note: string; dates: string; delete_url: string }[];
  back: string;
}

/** Private notes on someone: where they're based and how to reach them. */
export default function Known({ person, form, place_form, places, back }: Props) {
  return (
    <>
      <Back href={back}>{t("People")}</Back>
      <h1><Dot colour={person.colour} />{person.name}</h1>
      <p className="muted">{t("Your private notes: where they're based and how to reach them. Only you see this; it's never shared or used for anyone else.")}</p>

      <section className="card">
        <h2>{t("Where they're based")}</h2>
        {places.length ? (
          <ul className="people">
            {places.map((p) => (
              <li key={p.id}>
                <strong>{p.label}</strong>
                {p.dates && <span className="muted small">{p.dates}</span>}
                {p.note && <span className="muted small">{p.note}</span>}
                <PostButton to={p.delete_url} className="link danger small" aria-label={t("Remove {label}", { label: p.label })}>{t("remove")}</PostButton>
              </li>
            ))}
          </ul>
        ) : <p className="muted">{t("No places yet.")}</p>}
        {/* A new key once a place is added, so the picker starts empty again. */}
        <Form className="form add-place" key={places.length} keepScroll>
          <input type="hidden" name="add_place" value="1" />
          <PlacePicker form={place_form} label={t("Add a place")} />
          <Fields form={place_form} names={["scope", "from_date", "until_date", "note"]} />
          <FormErrors form={place_form} />
          <button type="submit" className="button secondary">{t("Add place")}</button>
        </Form>
      </section>

      <Form className="card form">
        <h2>{t("Notes")}</h2>
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Fields form={form} names={["how_known", "reach_out", "tags", "last_met", "can_host", "lead_weeks"]} />
        <Field field={form.fields.muted} />
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={back}>{t("Back to People")}</a>
        </div>
      </Form>
    </>
  );
}
