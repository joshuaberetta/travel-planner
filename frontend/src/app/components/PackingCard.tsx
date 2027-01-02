/* Packing lists on the page of the trip or stay they are for. Only ever the
   viewer's own (travel/packing.py). */
import { PageHead } from "@/components/bits";
import { PostButton } from "@/lib/router";
import { t } from "../../i18n";
import "../../styles/packing.css";

export interface ListHead {
  code: string; name: string; template: boolean; items: number; packed: number; made: string; url: string;
  for: { kind: "trip" | "stay"; id: number; label: string; url: string } | null;
}
export interface PackingData { lists: ListHead[]; make: string; for: string }

/** "12 of 20", said in full to a screen reader. */
export function Packed({ items, packed }: { items: number; packed: number }) {
  if (!items) return <span className="muted small">{t("Nothing on it yet")}</span>;
  return (
    <span className="pk-count">
      <progress max={items} value={packed} aria-hidden="true" />
      <span className="small">{t("{packed} of {items} packed", { packed, items })}</span>
    </span>
  );
}

export function ListRows({ lists, place }: { lists: ListHead[]; place?: boolean }) {
  return (
    <ul className="pk-lists">
      {lists.map((l) => (
        <li key={l.code} className="card" data-opens={l.url}>
          <div>
            <strong><a href={l.url}><bdi>{l.name}</bdi></a></strong>
            {place && l.for && l.for.label !== l.name && <div className="muted small">{l.for.label}</div>}
          </div>
          {l.template ? <span className="muted small">{t("Template")}</span> : <Packed items={l.items} packed={l.packed} />}
        </li>
      ))}
    </ul>
  );
}

export function PackingCard({ data, small }: { data: PackingData; small?: boolean }) {
  const make = <PostButton to={data.make} data={{ for: data.for }} className="button secondary small">{t("+ Packing list")}</PostButton>;
  if (small) {
    return (
      <div className="pk-small">
        {data.lists.length > 0 ? <ListRows lists={data.lists} /> : make}
        <span className="muted small">{t("Only you see your packing lists.")}</span>
      </div>
    );
  }
  return (
    <section>
      <PageHead level={2} title={t("Packing")}>{make}</PageHead>
      {data.lists.length > 0 ? <ListRows lists={data.lists} /> : <p className="muted small">{t("No packing list for this yet. Only you see your packing lists.")}</p>}
    </section>
  );
}
