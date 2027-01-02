/* All packing lists and templates, and starting a new one. */
import { type ListHead, ListRows } from "@/components/PackingCard";
import { Empty, PageHead } from "@/components/bits";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Target { value: string; label: string }
interface Props { lists: ListHead[]; templates: ListHead[]; targets: { trips: Target[]; stays: Target[] } }

const options = (rows: Target[]) => rows.map((r) => <option key={r.value} value={r.value}>{r.label}</option>);
const from = (rows: ListHead[]) => options(rows.map((l) => ({ value: l.code, label: l.name })));

export default function Lists({ lists, templates, targets }: Props) {
  return (
    <div className="narrow packing">
      <PageHead title={t("Packing lists")} />
      <p className="muted small">{t("Only you see your packing lists, also on a group trip.")}</p>
      {lists.length > 0 ? <ListRows lists={lists} place /> : <Empty>{t("No packing lists yet. Start the first one below.")}</Empty>}

      <h2 id="new">{t("New list")}</h2>
      <Form className="card pk-new">
        <label>{t("For")}
          <select name="for" defaultValue="">
            <option value="">{t("No trip or stay")}</option>
            {targets.trips.length > 0 && <optgroup label={t("Trips")}>{options(targets.trips)}</optgroup>}
            {targets.stays.length > 0 && <optgroup label={t("Stays")}>{options(targets.stays)}</optgroup>}
          </select>
        </label>
        <label>{t("Start with")}
          <select name="start" defaultValue="">
            <option value="">{t("An empty list")}</option>
            <option value="basics">{t("The basics, 12 things")}</option>
            {templates.length > 0 && <optgroup label={t("Your templates")}>{from(templates)}</optgroup>}
            {lists.length > 0 && <optgroup label={t("An earlier list, with nothing ticked")}>{from(lists)}</optgroup>}
          </select>
        </label>
        <label>{t("Name")}<input name="name" maxLength={80} placeholder={t("Named after the trip or stay if left empty")} /></label>
        <button type="submit" className="button">{t("Make the list")}</button>
      </Form>

      {templates.length > 0 && <><h2>{t("Your templates")}</h2><ListRows lists={templates} /></>}
    </div>
  );
}
