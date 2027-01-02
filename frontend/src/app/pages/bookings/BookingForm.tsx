import { useState } from "react";
import { Field, Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";
import { PasteBox } from "./Paste";

interface Props {
  heading: string; form: DjangoForm; time_zones: string[]; cancel: string; delete_url: string | null;
  leg_kinds: [string, string][]; ticket: { url: string | null; name: string; upload: string } | null;
  zones?: { there: string; from: string } | null; paste_url?: string | null;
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

const JOURNEYS = ["flight", "train", "bus", "ferry", "transfer"];
const groupOf = (kind: string) => (JOURNEYS.includes(kind) ? "journey" : kind === "lodging" || kind === "car" ? kind : "other");
/** What each kind of booking needs. The rest waits under "More details". */
const MAIN: Record<string, string[]> = {
  journey: ["kind", "title", "provider", "reference", "origin", "destination", "starts_at", "start_tz", "ends_at", "end_tz", "cost", "currency", "stay", "trip"],
  lodging: ["kind", "title", "provider", "reference", "destination", "starts_at", "start_tz", "ends_at", "cost", "currency", "cancel_by", "stay", "trip"],
  car: ["kind", "title", "provider", "reference", "destination", "starts_at", "start_tz", "ends_at", "cost", "currency", "cancel_by", "stay", "trip"],
  other: ["kind", "title", "provider", "reference", "destination", "starts_at", "start_tz", "ends_at", "party_size", "cost", "currency", "stay", "trip"],
};
const ALL = [
  "kind", "title", "provider", "reference", "origin", "destination", "starts_at", "start_tz", "ends_at", "end_tz", "seat", "party_size",
  "phone", "link", "cost", "currency", "stay", "trip", "cancel_by", "refund", "flex", "legs", "people", "source", "notes", "shared_with_group", "travellers",
];
const FLEX = ["early_checkin", "early_checkin_time", "early_checkin_fee", "late_checkout", "late_checkout_time", "late_checkout_fee"];
const WIDE = ["flex", "legs", "people", "notes", "shared_with_group", "travellers", "more"];

export default function BookingForm({ heading, form, time_zones, cancel, delete_url, leg_kinds, ticket, zones, paste_url }: Props) {
  const hasTrips = (form.fields.trip?.choices?.length ?? 0) > 1;
  const [kind, setKind] = useState(String(form.fields.kind?.value ?? ""));
  const [clock, setClock] = useState<{ start: string; end: string } | null>(null);
  // What the two times are called depends on what is booked.
  const times: Record<string, [string, string]> = {
    car: [t("Pick-up"), t("Return")],
    lodging: [t("Check-in"), t("Check-out")],
    restaurant: [t("Starts"), t("Ends")], experience: [t("Starts"), t("Ends")], ticket: [t("Starts"), t("Ends")], other: [t("Starts"), t("Ends")],
  };
  const [startLabel, endLabel] = times[kind] ?? [t("Departs"), t("Arrives")];
  const group = groupOf(kind);
  const has = (n: string) => (n === "flex" ? FLEX.some((f) => form.fields[f]) : n === "trip" ? hasTrips : Boolean(form.fields[n]));
  const filled = (n: string) => (n === "flex" ? FLEX : [n]).some((f) => {
    const field = form.fields[f];
    if (!field) return false;
    const v = field.value;
    return field.errors.length > 0 || (Array.isArray(v) ? v.length > 0 : v !== null && v !== undefined && v !== "" && v !== false && v !== "[]");
  });
  const main = MAIN[group].filter(has);
  const rest = ALL.filter((n) => has(n) && !main.includes(n));
  // Open from the start when something in there is filled in or has an error.
  const [open, setOpen] = useState(() => rest.some(filled));

  const change = (ev: React.FormEvent<HTMLDivElement>) => {
    const el = ev.target as unknown as HTMLSelectElement;
    if (el.name !== form.fields.kind?.html_name) return;
    // A new booking moves to the clock its kind starts on: a journey leaves from where you are before.
    if (zones && JOURNEYS.includes(el.value) !== JOURNEYS.includes(kind)) {
      const journey = JOURNEYS.includes(el.value);
      setClock({ start: journey ? zones.from : zones.there, end: journey && zones.from !== zones.there ? zones.there : "" });
    }
    setKind(el.value);
  };

  const show = (n: string) => {
    const f = form.fields;
    switch (n) {
      case "starts_at": return <Field field={f.starts_at} label={startLabel} />;
      case "ends_at": return <Field field={f.ends_at} label={endLabel} />;
      case "start_tz": return <Field key={clock?.start} field={clock ? { ...f.start_tz, value: clock.start } : f.start_tz} />;
      case "end_tz": return <Field key={clock?.end} field={clock ? { ...f.end_tz, value: clock.end } : f.end_tz} />;
      case "destination": return <Field field={f.destination} label={group === "journey" ? undefined : t("Where")} />;
      case "flex": return (
        <fieldset className="legs-edit">
          <legend>{t("Early check-in and late checkout")}</legend>
          <p className="muted small">{t("For a place to stay. Leave empty until you have asked.")}</p>
          <Fields form={form} names={FLEX} />
        </fieldset>
      );
      case "legs": return <Legs name={f.legs.html_name} start={f.legs.value as string} kinds={leg_kinds} />;
      default: return <Field field={f[n]} />;
    }
  };
  // One list, so a field keeps what was typed when the kind changes and it moves.
  const item = (n: string, folded: boolean) => (
    <div key={n} hidden={folded && !open} className={WIDE.includes(n) ? "wide" : undefined}>{show(n)}</div>
  );

  return (
    <div className="narrow">
      <h1>{heading}</h1>
      {paste_url && (
        <details className="card brief">
          <summary>{t("Paste a confirmation")}</summary>
          <PasteBox url={paste_url} />
        </details>
      )}
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={{ ...form, order: form.order.filter((n) => n !== "legs") }} />
        <div className="form-grid booking-fields" onChange={change}>
          {main.map((n) => item(n, false))}
          {rest.length > 0 && (
            <div key="more" className="wide more-toggle">
              <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
                {open ? t("Fewer details") : t("More details")}
              </button>
              {!open && <span className="muted small"> · {t("seat, phone, link, who it is for, notes")}</span>}
            </div>
          )}
          {rest.map((n) => item(n, true))}
        </div>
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
