import { useState } from "react";
import { Field, Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Props {
  heading: string; form: DjangoForm; time_zones: string[]; cancel: string; delete_url: string | null;
  leg_kinds: [string, string][]; ticket: { url: string | null; name: string; upload: string } | null;
}
interface Leg { kind: string; origin: string; destination: string; departs: string; arrives: string }

/** The parts of a journey on one ticket. They travel to the server as JSON in a hidden field. */
function Legs({ name, start, kinds }: { name: string; start: string; kinds: [string, string][] }) {
  const [legs, setLegs] = useState<Leg[]>(() => { try { return JSON.parse(start || "[]") as Leg[]; } catch { return []; } });
  const set = (i: number, patch: Partial<Leg>) => setLegs(legs.map((l, n) => (n === i ? { ...l, ...patch } : l)));
  return (
    <fieldset className="legs-edit">
      <legend>{t("Parts of the journey")}</legend>
      <p className="muted small">{t("For one ticket that covers several legs, such as a van and then a ferry. Leave empty otherwise.")}</p>
      <input type="hidden" name={name} value={JSON.stringify(legs)} />
      {legs.map((l, i) => (
        <div key={i} className="leg-row">
          <select aria-label={t("Kind")} value={l.kind} onChange={(e) => set(i, { kind: e.target.value })}>
            {kinds.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
          <input aria-label={t("From")} placeholder={t("From")} value={l.origin} onChange={(e) => set(i, { origin: e.target.value })} />
          <input aria-label={t("To")} placeholder={t("To")} value={l.destination} onChange={(e) => set(i, { destination: e.target.value })} />
          <input aria-label={t("Departs")} type="time" value={l.departs.slice(-5)} onChange={(e) => set(i, { departs: e.target.value })} />
          <input aria-label={t("Arrives")} type="time" value={l.arrives.slice(-5)} onChange={(e) => set(i, { arrives: e.target.value })} />
          <button type="button" className="link" onClick={() => setLegs(legs.filter((_, n) => n !== i))}>{t("Remove")}</button>
        </div>
      ))}
      <button type="button" className="button secondary small" onClick={() => setLegs([...legs, { kind: "transfer", origin: legs.at(-1)?.destination ?? "", destination: "", departs: "", arrives: "" }])}>{t("+ Part")}</button>
    </fieldset>
  );
}

export default function BookingForm({ heading, form, time_zones, cancel, delete_url, leg_kinds, ticket }: Props) {
  const hasTrips = (form.fields.trip?.choices?.length ?? 0) > 1;
  const [kind, setKind] = useState(String(form.fields.kind?.value ?? ""));
  // What the two times are called depends on what is booked.
  const times: Record<string, [string, string]> = {
    car: [t("Pick-up"), t("Return")],
    lodging: [t("Check-in"), t("Check-out")],
    restaurant: [t("Starts"), t("Ends")], experience: [t("Starts"), t("Ends")], ticket: [t("Starts"), t("Ends")], other: [t("Starts"), t("Ends")],
  };
  const [startLabel, endLabel] = times[kind] ?? [t("Departs"), t("Arrives")];
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={{ ...form, order: form.order.filter((n) => n !== "legs") }} />
        <div onChange={(ev) => { const el = ev.target as unknown as HTMLSelectElement; if (el.name === form.fields.kind?.html_name) setKind(el.value); }}>
          <Fields form={form} names={["kind", "title", "provider", "reference", "origin", "destination"]} />
        </div>
        <Field field={form.fields.starts_at} label={startLabel} />
        <Field field={form.fields.start_tz} />
        <Field field={form.fields.ends_at} label={endLabel} />
        <Field field={form.fields.end_tz} />
        <Fields form={form} names={[
          "seat", "party_size", "phone", "link", "cost", "currency", "stay", ...(hasTrips ? ["trip"] : []),
        ]} />
        <fieldset className="legs-edit">
          <legend>{t("Early check-in and late checkout")}</legend>
          <p className="muted small">{t("For a place to stay. Leave empty until you have asked.")}</p>
          <Fields form={form} names={["early_checkin", "early_checkin_time", "early_checkin_fee", "late_checkout", "late_checkout_time", "late_checkout_fee"]} />
        </fieldset>
        <Legs name={form.fields.legs.html_name} start={form.fields.legs.value as string} kinds={leg_kinds} />
        <Field field={form.fields.people} />
        <Fields form={form} names={["cancel_by", "refund"]} />
        <Field field={form.fields.source} />
        <Field field={form.fields.notes} />
        {form.fields.shared_with_group && (
          <>
            <Field field={form.fields.shared_with_group} />
            <Field field={form.fields.travellers} />
          </>
        )}
        <datalist id="time-zones">{time_zones.map((z) => <option key={z} value={z} />)}</datalist>
        <FormActions cancel={cancel} deleteUrl={delete_url} />
      </Form>
      {ticket && (
        <Form className="card form" action={ticket.upload} encType="multipart/form-data" native>
          <h2>{t("Ticket or confirmation")}</h2>
          {ticket.url
            ? <p><a href={ticket.url} target="_blank" rel="noreferrer">{ticket.name || t("Open the file")}</a></p>
            : <p className="muted small">{t("A PDF or a picture, up to 10 MB. Only you can open it.")}</p>}
          <input type="file" name="ticket" accept="application/pdf,image/jpeg,image/png,image/webp" required={!ticket.url} />
          <div className="form-actions">
            <button type="submit" className="button secondary">{ticket.url ? t("Replace the file") : t("Attach the file")}</button>
            {ticket.url && <button type="submit" name="remove" value="1" className="link" formNoValidate>{t("Remove the file")}</button>}
          </div>
        </Form>
      )}
    </div>
  );
}
