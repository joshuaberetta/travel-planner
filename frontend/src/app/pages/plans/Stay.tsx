import "../../../styles/whatson.css";
import { Copy, CopyField } from "@/components/CopyField";
import { Bookings, type BookingData } from "@/components/Bookings";
import { Back, DeleteButton, Dot, Out, PageHead, type LinkRef, type PersonRef, Prose, Who } from "@/components/bits";
import { Findings, type FindingData } from "@/components/Finding";
import { Briefs, type Brief, KnownMatches, type KnownMatch } from "@/components/Known";
import { type PackingData, PackingCard } from "@/components/PackingCard";
import { OwnNote, type OwnNoteData, SuggestDelete, Together, type TogetherData } from "@/components/Together";
import "../../../styles/together.css";
import { WorldMap } from "@/components/WorldMap";
import { Form, PostButton } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

interface StayData {
  id: number; level: string; heading: string; person: PersonRef; companions: string[]; where: string; dates: string;
  nights: number | null; approximate: boolean; category: string | null; category_label: string; status: string;
  status_label: string; notes: string; trip: LinkRef | null; visibility: string; seen_by: { name: string; level: string }[] | null; has_group_levels: boolean;
  map: { lat: number; lng: number; zoom: number; label: string; country: string };
}
interface EventData {
  id: number; title: string; url: string; link: string; dates: string; place: string; category: string; category_label: string;
  only_me?: boolean; notes: string; edit_url: string | null; delete_url: string | null;
}
interface Limit {
  person_id: number; name: string; you: boolean; where: string; status: string; reason: string; message: string;
  last_legal_day: string | null; basis?: string; note?: string; extended_from?: string | null; days_left?: number; days_past?: number;
  onward?: { booking_id: number; leaves: string } | null;
  /** As the Visas page has it, the visas held counted in. */
  by_visa?: { last: string; says: string; known: boolean; over: boolean; left: number | null };
}
interface Limits { rows: Limit[]; save: string; details: string; visas?: string; bases: { value: string; label: string }[] }
interface Props {
  limits?: Limits;
  stay: StayData;
  editable: boolean;
  urls: { edit: string; delete: string; add_event: string; add_booking: string; add_step: string; guide: string } | null;
  events: EventData[] | null;
  findings: FindingData[];
  briefs: Brief[];
  bookings: BookingData[] | null;
  known: KnownMatch[] | null;
  visiting: { id: number; person: PersonRef; when: string; kind: string; km: number | null; kind_label: string; distance: string; theirs: { label: string; url: string; dates: string } }[] | null;
  /** There when nobody follows the person, so that nobody can see the stay whatever it says. */
  unseen?: { link: string; make: string; chosen: boolean };
  /** The user's own lists for it; there when they have packing lists on. */
  packing?: PackingData;
  /** On your own stay: who edits it with you, and who could. */
  together?: TogetherData;
  /** On someone else's: what you can do there as their travel partner. */
  partner?: { name: string; edit: string; add_event: string; add_booking: string; suggest: string; suggested: boolean; trip: LinkRef | null };
  own_note?: OwnNoteData;
  offers?: { kind: string; text: string; partner: string; url: string }[];
}

/** How long each traveller may stay: the day they typed in, or plainly "not checked". Only the user sees it. */
function StayLimits({ limits }: { limits: Limits }) {
  // Nothing known for anyone: one closed line, not a page that opens with what is missing.
  const unknown = limits.rows.every((row) => row.status === "not_checked" && !row.by_visa?.known);
  const body = (
    <>
      <p className="muted small">{t("Enter the last legal day from the passport stamp or visa. It beats any general rule, and reminders run from it. Only you see this; never enter a passport number.")}{limits.visas && <> <a href={limits.visas}>{t("Your visas and days left")}</a></>}</p>
      <ul className="limit-list">
        {limits.rows.map((row) => (
          <li key={row.person_id} className={`card limit limit-${row.status}`}>
            <p>
              <strong>{row.you ? t("You") : row.name}</strong>{" "}
              <span className={`pill ${row.status === "not_checked" ? "kind" : ""}`}>
                {row.status === "entered" ? t("Last legal day entered") : row.status === "not_checked" || row.by_visa?.known === false ? t("Not checked") : row.status === "general_rule" ? t("General rule only") : t("No limit looked for")}
              </span>
            </p>
            {row.by_visa?.known === false ? <p>{row.by_visa.says}</p> : <p>{row.message}</p>}
            {row.by_visa?.known && (
              <p>
                <span className={`pill ${row.by_visa.over ? "kind" : ""}`}>{row.by_visa.last ? t("Last legal day {day}", { day: row.by_visa.last }) : t("No days left when it begins")}</span>{" "}
                <span className="muted small">
                  {row.by_visa.says}
                  {row.by_visa.left !== null && <> · {row.by_visa.left < 0 ? tn("your plan runs {n} day past it", "your plan runs {n} days past it", -row.by_visa.left) : tn("{n} day to spare after your plan", "{n} days to spare after your plan", row.by_visa.left)}</>}
                </span>
              </p>
            )}
            {row.status === "entered" && (
              <p className="small muted">
                {(row.days_left ?? 0) >= 0 ? tn("{n} day left", "{n} days left", row.days_left ?? 0) : t("Past the last legal day")}
                {row.extended_from && <> · {t("Extended from {day}", { day: row.extended_from })}</>}
                {" · "}{row.onward ? t("Booked travel out: {day}", { day: row.onward.leaves }) : t("No travel out booked")}
              </p>
            )}
            {row.reason === "no_nationality" && row.you && <p className="small"><a href={limits.details}>{t("Add your nationality and passport expiry")}</a></p>}
            <details>
              <summary>{row.last_legal_day ? t("Change or extend") : t("Enter the last legal day")}</summary>
              <Form action={limits.save} className="inline-form">
                <input type="hidden" name="person" value={row.person_id} />
                <label>{t("Last legal day")}<input type="date" name="last_day" defaultValue={row.last_legal_day ?? ""} required /></label>
                <label>{t("From")}
                  <select name="basis" defaultValue={row.basis ?? "stamp"}>
                    {limits.bases.map((b) => <option key={b.value} value={b.value}>{b.label}</option>)}
                  </select>
                </label>
                <label>{t("Note")}<input name="note" maxLength={120} defaultValue={row.note ?? ""} placeholder={t("e.g. tourist stamp")} /></label>
                <button className="button small">{t("Save")}</button>
                {row.last_legal_day && <button className="button secondary small" name="clear" value="1" formNoValidate>{t("Clear")}</button>}
              </Form>
            </details>
          </li>
        ))}
      </ul>
    </>
  );
  if (unknown) {
    return (
      <details className="stay-limits fold">
        <summary>{limits.rows.some((row) => row.you && row.reason === "no_nationality") ? t("Visa days: add your nationality to check") : t("Visa days: not checked yet")}</summary>
        {body}
      </details>
    );
  }
  return (
    <section className="stay-limits">
      <h2>{t("How long you can stay")}</h2>
      {body}
    </section>
  );
}

export default function Stay({ stay, editable, urls, events, findings, briefs, bookings, known, visiting, offers, limits, unseen, packing, together, partner, own_note }: Props) {
  return (
    <>
      <Back href="/stays/">{t("All stays")}</Back>
      <PageHead title={stay.heading}>
        {urls && (
          <>
            <a className="button secondary" href={urls.edit}>{t("Edit")}</a>
            <a className="button secondary" href={urls.add_event}>{t("+ Event")}</a>
            {urls.guide && <a className="button secondary" href={urls.guide}>{t("Place guide")}</a>}
            <a className="button danger" href={urls.delete}>{t("Delete")}</a>
          </>
        )}
        {partner && (
          <>
            <a className="button secondary" href={partner.edit}>{t("Edit")}</a>
            <a className="button secondary" href={partner.add_event}>{t("+ Event")}</a>
            {partner.add_booking && <a className="button secondary" href={partner.add_booking}>{t("+ Booking")}</a>}
          </>
        )}
        <Copy value={() => location.origin + location.pathname} label={t("Copy link")} text={t("Copy link")} />
      </PageHead>

      {partner && (
        <p className="muted">
          {t("{name}'s stay, which you edit together.", { name: partner.name })}{" "}
          {partner.trip && <>{t("In the trip")} <a href={partner.trip.url}><bdi>{partner.trip.label}</bdi></a>.{" "}</>}
          <SuggestDelete to={partner.suggest} name={partner.name} suggested={partner.suggested} />
        </p>
      )}
      <div className="detail-grid">
        <dl className="facts">
          <dt>{t("Who")}</dt><dd><Who person={stay.person} />{stay.companions.map((c) => `, ${c}`)}</dd>
          <dt>{t("Where")}</dt><dd>{stay.where}</dd>
          <dt>{t("When")}</dt>
          <dd>
            {stay.dates}
            {stay.nights !== null && <span className="muted"> ({stay.approximate ? tn("about {n} night", "about {n} nights", stay.nights) : tn("{n} night", "{n} nights", stay.nights)})</span>}
            {stay.approximate && <><br /><span className="muted small">{t("Dates not fixed yet")}</span></>}
          </dd>
          {stay.category && <><dt>{t("Category")}</dt><dd><span className={`pill cat-${stay.category}`}>{stay.category_label}</span></dd></>}
          <dt>{t("Status")}</dt><dd>{stay.status_label}</dd>
          {stay.trip && <><dt>{t("Trip")}</dt><dd><a href={stay.trip.url}>{stay.trip.label}</a> {!together?.with.length && <span className="muted small">{t("(only you see this)")}</span>}</dd></>}
          {editable && (
            <>
              <dt>{t("Visible to")}</dt>
              <dd>{unseen?.chosen ? (
                <>
                  {t("Nobody can see this yet. Share your follow link:")}
                  {unseen.link
                    ? <CopyField value={unseen.link} label={t("Your follow link")} />
                    : <div><PostButton to={unseen.make} data={{ do: "on", next: location.pathname }} className="button secondary small">{t("Make my follow link")}</PostButton></div>}
                </>
              ) : stay.visibility}
              {together && together.with.length > 0 && <div className="small">{t("and {names}, who edits it with you", { names: together.with.map((p) => p.name).join(", ") })}</div>}
              {stay.seen_by && (stay.seen_by.length
                ? stay.seen_by.map((p) => <div className="small" key={p.name}><strong>{p.name}</strong>{" · "}{p.level}</div>)
                : <div className="muted small">{t("Nobody on it can see it yet: they need an account, and you need to let them follow you.")}</div>)}
              {stay.has_group_levels && urls && <span className="muted small">{" "}<T text="(with group levels: <a>see the form</a>)" a={<a href={urls.edit} />} /></span>}</dd>
            </>
          )}
          {stay.notes && <><dt>{t("Notes")}</dt><dd><Prose text={stay.notes} /></dd></>}
        </dl>
        <WorldMap className="mini-map" label={t("Map: {label}", { label: stay.map.label })} start={stay.map} countries={[stay.map.country]}
          pins={[{
            key: "here", lng: stay.map.lng, lat: stay.map.lat, label: stay.map.label, title: stay.map.label,
            ring: stay.person.colour, className: stay.category ? `cat-${stay.category}` : "",
          }]} />
      </div>

      {together && urls && <Together data={together} kind="stay" id={stay.id} remove={urls.delete} />}
      {own_note && <OwnNote {...own_note} />}

      {limits && <StayLimits limits={limits} />}

      {(findings.length > 0 || urls) && (
        <>
          <PageHead level={2} title={t("Before you go")}>{urls && <a className="button secondary small" href={urls.add_step}>{t("+ Step")}</a>}</PageHead>
          {findings.length > 0 && <Findings list={findings} />}
          <p className="small"><a href="/todo/">{t("Your whole list")}</a></p>
        </>
      )}

      {packing && <PackingCard data={packing} />}

      {events && (
        <>
          <h2>{t("Events")}</h2>
          {events.length ? (
            <ul className="events">
              {events.map((e) => (
                <li key={e.id} data-opens={e.url}>
                  <span className={`pill cat-${e.category}`}>{e.category_label}</span>{" "}
                  <strong><a href={e.url}>{e.title}</a></strong>{" "}
                  {e.only_me && <><span className="pill kind">{t("Only me")}</span>{" "}</>}
                  <span className="muted">{e.dates}{e.place && ` · ${e.place}`}</span>{e.link && <> · <Out href={e.link}>{t("Website")}</Out></>}
                  <Prose text={e.notes} className="small" />
                  {e.edit_url && <> <a href={e.edit_url}>{t("Edit")}</a></>}
                  {e.delete_url && <> <DeleteButton to={e.delete_url} ask={t("Delete {title}?", { title: e.title })} /></>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">{t("No events.")}{urls && <> <a href={urls.add_event}>{t("Add a conference, wedding, training…")}</a></>}</p>
          )}
        </>
      )}

      {bookings && (editable ? (
        <>
          <PageHead level={2} title={t("Bookings")}>{urls && <a className="button secondary small" href={urls.add_booking}>{t("+ Booking")}</a>}</PageHead>
          {bookings.length ? <Bookings list={bookings} /> : <p className="muted">{stay.seen_by ? t("Nothing booked for this stay yet. Only you see bookings, and the people on it you gave Full.") : t("Nothing booked for this stay yet. Only you see bookings, and followers you gave Full.")}</p>}
        </>
      ) : (
        <><h2>{t("Bookings")}</h2><Bookings list={bookings} /></>
      ))}

      {offers && offers.length > 0 && (
        <section className="card partners">
          <h2>{t("Still to book")}</h2>
          <ul>{offers.map((o) => <li key={o.kind}><a href={o.url} target="_blank" rel="noopener sponsored">{o.text}</a></li>)}</ul>
          <p className="muted small">{t("These open a partner's site with your city and dates. We may earn a commission if you book, at no cost to you.")}</p>
        </section>
      )}

      {briefs.length > 0 && <><h2>{t("About this place")}</h2><Briefs list={briefs} /></>}

      {visiting && visiting.length > 0 && (
        <>
          <h2>{t("Travelling here too")}</h2>
          <ul className="known-matches">
            {visiting.map((v) => (
              <li key={v.id}>
                <Dot colour={v.person.colour} /><strong>{v.person.name}</strong>{" "}
                <span className="muted small">{v.when} · {v.kind === "overlap" && !v.km ? v.kind_label.toLowerCase() : `${v.kind_label.toLowerCase()} · ${v.distance}`}</span>
                <div className="small"><a href={v.theirs.url}>{v.theirs.label}</a> <span className="muted">{v.theirs.dates}</span></div>
              </li>
            ))}
          </ul>
        </>
      )}

      {known && (
        <>
          <h2>{t("Based near here")}</h2>
          {known.length ? <KnownMatches list={known} />
            : <p className="muted"><T text="Nobody yet. Add where friends and colleagues are based from the <a>People</a> page; only you see it." a={<a href="/people/" />} /></p>}
        </>
      )}
    </>
  );
}
