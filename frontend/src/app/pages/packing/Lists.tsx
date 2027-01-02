/* All packing lists and templates, and starting a new one. */
import { useState } from "react";
import { type ListHead, ListRows } from "@/components/PackingCard";
import { Empty, PageHead } from "@/components/bits";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Target { value: string; label: string }
interface Props { /** why no list was made */ wrong: string; lists: ListHead[]; templates: ListHead[]; targets: { trips: Target[]; stays: Target[] } }

const options = (rows: Target[]) => rows.map((r) => <option key={r.value} value={r.value}>{r.label}</option>);
/** A list and the template made of it have the same name: each says which it is. */
const from = (rows: ListHead[]) => options(rows.map((l) => ({
  value: l.code,
  label: [l.name, l.template ? t("Template") : l.for && l.for.label !== l.name && l.for.label, t("made {date}", { date: l.made })].filter(Boolean).join(" · "),
})));

export default function Lists({ wrong, lists, templates, targets }: Props) {
  const [target, setTarget] = useState(""), [start, setStart] = useState("");
  // A trip, a stay or another list gives its name; nothing else does.
  const named = !!target || !["", "basics"].includes(start);
  return (
    <div className="narrow packing">
      <PageHead title={t("Packing lists")} />
      <p className="muted small">{t("Only you see your packing lists, also on a group trip.")}</p>
      {lists.length > 0 ? <ListRows lists={lists} place /> : <Empty>{t("No packing lists yet. Start the first one below.")}</Empty>}

      <h2 id="new">{t("New list")}</h2>
      <Form className="card pk-new">
        <label>{t("For")}
          <select name="for" value={target} onChange={(ev) => setTarget(ev.target.value)}>
            <option value="">{t("No trip or stay")}</option>
            {targets.trips.length > 0 && <optgroup label={t("Trips")}>{options(targets.trips)}</optgroup>}
            {targets.stays.length > 0 && <optgroup label={t("Stays")}>{options(targets.stays)}</optgroup>}
          </select>
        </label>
        <label>{t("Start with")}
          <select name="start" value={start} onChange={(ev) => setStart(ev.target.value)}>
            <option value="">{t("An empty list")}</option>
            <option value="basics">{t("The basics, 12 things")}</option>
            {templates.length > 0 && <optgroup label={t("Your templates")}>{from(templates)}</optgroup>}
            {lists.length > 0 && <optgroup label={t("An earlier list, with nothing ticked")}>{from(lists)}</optgroup>}
          </select>
        </label>
        <label><span>{t("Name")}{!named && " *"}</span>
          <input name="name" required={!named} aria-invalid={!!wrong} aria-describedby={wrong ? "new-wrong" : undefined}
            placeholder={target ? t("Named after the trip or stay if left empty") : named ? t("Named after that list if left empty") : t("Such as: Weekend in the hills")} />
          {wrong && <small id="new-wrong" role="alert" className="error">{wrong}</small>}
        </label>
        <button type="submit" className="button">{t("Make the list")}</button>
      </Form>

      {templates.length > 0 && <><h2>{t("Your templates")}</h2><ListRows lists={templates} /></>}
    </div>
  );
}
