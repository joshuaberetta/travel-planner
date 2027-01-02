/* What to edit together with a partner: tick, then read what they will see. */
import "../../../styles/together.css";
import { Back, Prose } from "@/components/bits";
import { costsNote } from "@/components/Together";
import { Form } from "@/lib/router";
import { t, tn } from "../../../i18n";

interface Item { kind: "stay" | "trip"; id: number; label: string; dates: string; private?: boolean }
interface Preview extends Item { notes: string; events: { title: string; notes: string }[]; bookings: string[]; companions: string[]; kept?: number }
interface Props { name: string; here: string; cancel: string; stays: Item[]; trips: Item[]; preview: Preview[] }

function Ticks({ items }: { items: Item[] }) {
  return (
    <div className="pick-list">
      {items.map((i) => (
        <label key={i.id}>
          <input type="checkbox" name={i.kind} value={i.id} />{" "}
          <span><bdi>{i.label}</bdi> <span className="muted small">{i.dates}{i.private && ` · ${t("only you see it now")}`}</span></span>
        </label>
      ))}
    </div>
  );
}

function Shown({ p, name }: { p: Preview; name: string }) {
  return (
    <section className="card">
      <h2><bdi>{p.label}</bdi></h2>
      {p.dates && <p className="muted small">{p.dates}</p>}
      {p.private && <p>{t("Only you see this now. {name} will see and edit it.", { name })}</p>}
      <h3>{t("Notes")}</h3>
      {p.notes ? <Prose text={p.notes} /> : <p className="muted small">{t("No notes.")}</p>}
      {p.companions.length > 0 && <><h3>{t("Companions")}</h3><p>{p.companions.join(", ")}</p></>}
      {p.events.length > 0 && <><h3>{t("Events")}</h3><ul>{p.events.map((e, i) => <li key={i}><bdi>{e.title}</bdi>{e.notes && <Prose text={e.notes} className="small" />}</li>)}</ul></>}
      {p.bookings.length > 0 && <><h3>{t("Bookings, without what they cost")}</h3><ul>{p.bookings.map((b, i) => <li key={i}><bdi>{b}</bdi></li>)}</ul></>}
      {Boolean(p.kept) && <p className="muted small">{tn("{n} event marked “Only me” stays hidden.", "{n} events marked “Only me” stay hidden.", p.kept!)}</p>}
      {p.kind === "trip" && <p className="muted small">{t("Only its name and notes open. Its stays open one by one, and {name} isn't told of the others.", { name })}</p>}
    </section>
  );
}

export default function PartnerChoose({ name, here, cancel, stays, trips, preview }: Props) {
  if (preview.length) {
    return (
      <div className="narrow partners-page">
        <Back href={here}>{t("Choose again")}</Back>
        <h1>{t("What {name} will see", { name })}</h1>
        <p>{t("Read the notes before you go on: {name} can read and change all of this.", { name })}</p>
        {preview.map((p) => <Shown key={`${p.kind}${p.id}`} p={p} name={name} />)}
        <p className="muted small">{costsNote()} {t("Something only for you? Move it to “Just for me” on the stay's page first.")}</p>
        <Form action={here}>
          {preview.map((p) => <input key={`${p.kind}${p.id}`} type="hidden" name={p.kind} value={p.id} />)}
          <div className="form-actions"><button type="submit" className="button">{t("Edit together with {name}", { name })}</button><a href={cancel}>{t("Cancel")}</a></div>
        </Form>
      </div>
    );
  }
  return (
    <div className="narrow partners-page">
      <Back href={cancel}>{t("Travel partners")}</Back>
      <h1>{t("Edit together with {name}", { name })}</h1>
      <p>{t("Tick what {name} can see and edit. You read what they will see before anything opens.", { name })}</p>
      {/* A visit of its own, so that Back returns to the ticks. */}
      <Form action={here} method="get" className="card form">
        {stays.length > 0 && <fieldset className="field"><legend>{t("Stays")}</legend><Ticks items={stays} /></fieldset>}
        {trips.length > 0 && <fieldset className="field"><legend>{t("Trips")}</legend><Ticks items={trips} /></fieldset>}
        {stays.length + trips.length > 0
          ? <div className="form-actions"><button type="submit" className="button">{t("Next")}</button><a href={cancel}>{t("Cancel")}</a></div>
          : <p className="muted">{t("Nothing left to choose: everything of yours from today on is edited together already, or you have no plans yet.")}</p>}
      </Form>
      <p className="muted small">{t("A stay that is over can be opened from its own page. A group trip has its own roles.")}</p>
    </div>
  );
}
