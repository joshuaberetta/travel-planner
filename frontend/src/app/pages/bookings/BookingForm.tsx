import { useState } from "react";
import { Field, Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { WithFile } from "@/components/ChatFiles";
import { PdfLink, Receipt, type ReceiptFile } from "@/components/Receipt";
import { Form, PostButton } from "@/lib/router";
import { t, tn } from "../../../i18n";
import { PasteBox } from "./Paste";

interface Props {
  heading: string; form: DjangoForm; time_zones: string[]; cancel: string; delete_url: string | null;
  leg_kinds: [string, string][]; ticket: { files: (ReceiptFile & { id: number; name: string })[]; upload: string; max: number; partners?: string[]; shared?: number[] } | null; with_file?: Parameters<typeof WithFile>[0]["file"];
  zones?: { there: string; from: string } | null; paste_url?: string | null;
  /** Whose booking it becomes, when it is added to a travel partner's stay. */
  for_partner?: string;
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

export default function BookingForm({ heading, form, time_zones, cancel, delete_url, leg_kinds, ticket, zones, paste_url, with_file, for_partner }: Props) {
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
      {for_partner && <p className="muted">{t("It goes on {name}'s stay and becomes {name}'s booking. What it costs isn't asked here.", { name: for_partner })}</p>}
      {paste_url && (
        <details className="card brief">
          <summary>{t("Paste a confirmation")}</summary>
          <PasteBox url={paste_url} />
        </details>
      )}
      <Form className="card form">
        <FormErrors form={form} />
        <WithFile file={with_file} />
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
        <section className="card form" aria-labelledby="files">
          <h2 id="files">{t("Tickets and documents")}</h2>
          {ticket.files.length > 0 && (
            <ul className="receipt-files">
              {ticket.files.map((file) => (
                <li key={file.id}>
                  {file.pdf ? <PdfLink file={{ ...file, document: true }} /> : <span className="receipt-side"><Receipt file={{ ...file, document: true }} alt={file.name} look="side" /><span dir="auto">{file.name}</span></span>}
                  {ticket.partners && (ticket.shared?.includes(file.id)
                    ? <PostButton className="link" to={ticket.upload} data={{ share: file.id }}>{t("Stop showing it to {names}", { names: ticket.partners.join(", ") })}</PostButton>
                    : <PostButton className="link" to={ticket.upload} data={{ share: file.id, on: "1" }} confirm={t("Show “{name}” to {names}? They can open and download it.", { name: file.name, names: ticket.partners.join(", ") })}>{t("Show to {names}", { names: ticket.partners.join(", ") })}</PostButton>)}
                  <PostButton className="link" to={ticket.upload} data={{ remove: file.id }} danger confirm={t("Remove “{name}”?", { name: file.name })}>{t("Remove")}</PostButton>
                </li>
              ))}
            </ul>
          )}
          {ticket.files.length < ticket.max ? (
            <Form action={ticket.upload} encType="multipart/form-data" native>
              <p className="muted small">{ticket.shared?.length ? t("PDFs or pictures, up to 10 MB each, kept as they are so that a code still scans. Only you can open them, along with a travel partner you show one to and an assistant you let see your bookings.") : t("PDFs or pictures, up to 10 MB each, kept as they are so that a code still scans. Only you can open them, and an assistant you let see your bookings.")}</p>
              <input type="file" name="ticket" accept="application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif" multiple={ticket.max - ticket.files.length > 1} required aria-label={t("Tickets and documents")} />
              <div className="form-actions"><button type="submit" className="button secondary">{t("Attach")}</button></div>
            </Form>
          ) : <p className="muted small">{tn("A booking holds {n} file at most.", "A booking holds {n} files at most.", ticket.max)}</p>}
        </section>
      )}
    </div>
  );
}
