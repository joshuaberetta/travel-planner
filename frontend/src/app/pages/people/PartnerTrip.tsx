/* A trip as the partner who edits it has it: its name, its notes and the stays
   that are edited together. */
import "../../../styles/together.css";
import { Back } from "@/components/bits";
import { Field, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { OwnNote, SuggestDelete } from "@/components/Together";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

interface One { id: number; label: string; dates: string; url?: string }
interface Props { title: string; name: string; form: DjangoForm; seen: string; here: string; suggested: boolean; stays: One[]; picks: One[]; own_note: string }

export default function PartnerTrip({ title, name, form, seen, here, suggested, stays, picks, own_note }: Props) {
  return (
    <div className="narrow partners-page">
      <Back href="/partners/">{t("Travel partners")}</Back>
      <h1><bdi>{title}</bdi></h1>
      <p className="muted">{t("{name}'s trip, which you edit together.", { name })}</p>

      <h2>{t("Stays")}</h2>
      {stays.length > 0 && (
        <div className="card"><ul className="plain">
          {stays.map((s) => (
            <li key={s.id}>
              <span><a href={s.url}><bdi>{s.label}</bdi></a> <span className="muted small">{s.dates}</span></span>
              <PostButton to={here} data={{ do: "out", stay: s.id }} className="link">{t("Take out")}</PostButton>
            </li>
          ))}
        </ul></div>
      )}
      <p className="muted small">{t("Only the stays you edit together are shown here, by date. There may be others.")}</p>
      {picks.length > 0 && (
        <Form action={here} className="inline-form" keepScroll>
          <input type="hidden" name="do" value="add" />
          <select name="stay" aria-label={t("Add a stay")}>{picks.map((s) => <option key={s.id} value={s.id}>{s.label} ({s.dates})</option>)}</select>
          <button type="submit" className="button secondary small">{t("Add a stay")}</button>
        </Form>
      )}

      <Form className="card form" action={here}>
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <input type="hidden" name="seen" value={seen} />
        <Field field={form.fields.title} />
        <Field field={form.fields.notes} />
        <div className="form-actions"><button type="submit" className="button">{t("Save")}</button></div>
      </Form>

      <OwnNote text={own_note} save={here} data={{ do: "note" }} />
      <p><SuggestDelete to={here} name={name} suggested={suggested} data={{ do: "delete" }} /></p>
    </div>
  );
}
