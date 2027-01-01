/* Starred places: somewhere you recommend, or were told about and want to
   go. A list and a map, grouped into named lists you can share by link. */
import { useEffect, useMemo, useRef, useState } from "react";
import { CopyField } from "@/components/CopyField";
import { Icon } from "@/components/Icon";
import { type MapHandle, type Pin, STREETS, WorldMap } from "@/components/WorldMap";
import { Empty, Out, PageHead, Prose } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { list as joined, t, T, tn } from "../../../i18n";
import "../../../styles/social.css";
import "../../../styles/starred.css";

export const wide = true;

export interface Place {
  id: number; title: string; city: string; country: string; country_name: string; kind: string; kind_label: string;
  note: string; link: string; bare_link?: boolean; map_link: string; google_place_id?: string; lat: number | null; lng: number | null; been: boolean;
  recommended_by?: string; private_note?: string; lists?: number[]; spot?: string; also?: string[];
  /** The owner's own adventures this place is linked to. */
  adventures?: { id: string; title: string; url: string }[];
}
interface List { id: number; name: string; intro: string; count: number; shared: boolean; link: string }
interface Props {
  places: Place[]; lists: List[]; kinds: [string, string][]; countries: { code: string; name: string }[]; urls: { tips: string; adventures?: string };
}

export const where = (p: Place) => (p.city && p.country_name ? t("{city}, {country}", { city: p.city, country: p.country_name }) : p.city || p.country_name);

const newest = (rows: { id: number }[]) => Math.max(0, ...rows.map((r) => r.id));

export function pinsOf(places: Place[]): Pin[] {
  return places.filter((p) => p.lat !== null && p.lng !== null).map((p) => ({
    key: String(p.id), lng: p.lng!, lat: p.lat!, label: p.title,
    title: t("{title}: {place}", { title: p.title, place: where(p) }), className: p.been ? "who me" : "who",
  }));
}

function PlaceForm({ place, lists, kinds, countries }: { place?: Place; lists: List[]; kinds: [string, string][]; countries: Props["countries"] }) {
  return (
    <Form className="form tip-form card" keepScroll>
      <input type="hidden" name="do" value="place" />
      {place && <input type="hidden" name="id" value={place.id} />}
      <label>{t("Its name")}<input name="title" maxLength={120} required defaultValue={place?.title} placeholder={t("A restaurant, a beach, a walk")} /></label>
      <label>{t("Country")}
        <select name="country" required defaultValue={place?.country ?? ""}>
          <option value="" disabled>{t("Choose…")}</option>
          {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
      </label>
      <label>{t("City or area (optional)")}<input name="city" maxLength={120} defaultValue={place?.city} /></label>
      <label>{t("What kind")}<select name="kind" defaultValue={place?.kind ?? "do"}>{kinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></label>
      <label className="full">{t("Link (optional)")}<input name="link" type="url" maxLength={2000} defaultValue={place?.link} placeholder="https://" />
        <span className="muted small">{t("A map link or the place's own page. A full Google Maps link also sets the pin.")}</span>
      </label>
      <label>{t("Latitude (optional)")}<input name="lat" inputMode="decimal" defaultValue={place?.lat ?? ""} /></label>
      <label>{t("Longitude (optional)")}<input name="lng" inputMode="decimal" defaultValue={place?.lng ?? ""} /></label>
      <fieldset className="full st-been">
        <legend>{t("Have you been?")}</legend>
        <label><input type="radio" name="been" value="yes" defaultChecked={place?.been ?? true} /> {t("Been there")}</label>
        <label><input type="radio" name="been" value="no" defaultChecked={place ? !place.been : false} /> {t("Want to go")}</label>
      </fieldset>
      <label className="full">{t("Note for friends")}<textarea name="note" rows={2} maxLength={1000} defaultValue={place?.note} placeholder={t("What makes it worth it, when to go, what to order")} />
        <span className="muted small">{t("Shown on any list you share, and to friends who can see where you've been.")}</span>
      </label>
      <label>{t("Who recommended it (optional)")}<input name="recommended_by" maxLength={120} defaultValue={place?.recommended_by} /></label>
      <label className="full">{t("Private note (optional)")}<textarea name="private_note" rows={2} maxLength={1000} defaultValue={place?.private_note} />
        <span className="muted small">{t("Only you see this and who recommended it.")}</span>
      </label>
      {lists.length > 0 && (
        <fieldset className="full st-been">
          <legend>{t("On these lists")}</legend>
          {lists.map((l) => <label key={l.id}><input type="checkbox" name="lists" value={l.id} defaultChecked={place?.lists?.includes(l.id)} /> {l.name}</label>)}
        </fieldset>
      )}
      <div className="form-actions full"><button type="submit" className="button">{place ? t("Save changes") : t("Star this place")}</button></div>
    </Form>
  );
}

export function PlaceCard({ place, picked, children }: { place: Place; picked?: boolean; children?: React.ReactNode }) {
  return (
    <li className={`st-place${picked ? " picked" : ""}`} id={`place-${place.id}`}>
      <p className="tip-head">
        <b>{place.title}</b>
        <span className="tag">{place.kind_label}</span>
        <span className={`tag ${place.been ? "st-yes" : "st-want"}`}>{place.been ? t("Been there") : t("Want to go")}</span>
        <span className="muted small">{where(place)}</span>
      </p>
      {place.note && <Prose text={place.note} />}
      <p className="small st-links">
        <Out href={place.map_link}>{t("Open in maps")}</Out>
        {place.link && !place.bare_link && place.link !== place.map_link && <Out href={place.link}>{t("Link")}</Out>}
        {place.lat === null && <span className="muted">{t("No pin yet")}</span>}
      </p>
      {children}
    </li>
  );
}

export default function Starred({ places, lists, kinds, countries, urls }: Props) {
  const [list, setList] = useState<number | "all">("all");
  const [kind, setKind] = useState("");
  const [been, setBeen] = useState<"" | "yes" | "no">("");
  const [picked, setPicked] = useState<string | null>(null);
  // The place being edited, and the page's places when it was opened: after
  // a save the page has new ones, and the form is closed.
  const [editing, setEditing] = useState<{ id: number; at: Place[] } | null>(null);
  const open = (id: number) => editing?.id === id && editing.at === places;
  const shown = useMemo(() => places.filter((p) => (list === "all" || p.lists?.includes(list)) && (!kind || p.kind === kind) && (!been || p.been === (been === "yes"))), [places, list, kind, been]);
  const pins = useMemo(() => pinsOf(shown), [shown]);
  // A place just added may be somewhere the map doesn't show now.
  const map = useRef<MapHandle>(null), last = newest(places), known = useRef(last);
  useEffect(() => {
    if (last > known.current) map.current?.reveal(String(last));
    known.current = last;
  }, [last]);
  const current = lists.find((l) => l.id === list);

  return (
    <div className="starred been">
      <PageHead title={t("Starred places")} />
      <p className="muted">{t("Places you'd recommend, and places people have told you about. Keep them in lists, see them on the map, and share a list by link when someone asks.")}</p>
      {urls.adventures && <p className="muted small"><T text="A starred place is a spot to use once you're somewhere. Something you'd make time for, with a length and people who'd join, goes in <a>Adventures</a>; link the spots that go with it from the adventure's page." a={<a href={urls.adventures} />} /></p>}

      <div className="st-filters" role="group" aria-label={t("Show")}>
        <label>{t("List")}
          <select value={list} onChange={(e) => setList(e.target.value === "all" ? "all" : Number(e.target.value))}>
            <option value="all">{t("All places")}</option>
            {lists.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.count})</option>)}
          </select>
        </label>
        <label>{t("What kind")}
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">{t("Any kind")}</option>
            {kinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
        <label>{t("Been?")}
          <select value={been} onChange={(e) => setBeen(e.target.value as "" | "yes" | "no")}>
            <option value="">{t("Either")}</option>
            <option value="yes">{t("Been there")}</option>
            <option value="no">{t("Want to go")}</option>
          </select>
        </label>
      </div>

      {current && (
        <section className="card st-list">
          <h2>{current.name}</h2>
          {current.shared ? (
            <>
              <p className="small">{t("Anyone with this link can read the list. They see each place, your note for friends and its links. Never your private notes, who recommended a place, or your trips.")}</p>
              <CopyField value={current.link} label={t("Link to this list")} />
              <p className="form-actions">
                <PostButton to="" data={{ do: "share", id: current.id }} confirm={t("Make a new link? The old one stops working.")} className="button secondary small">{t("Replace the link")}</PostButton>
                <PostButton to="" data={{ do: "unshare", id: current.id }} className="link">{t("Switch the link off")}</PostButton>
              </p>
            </>
          ) : (
            <>
              <p className="small muted">{t("Only you see this list. Make a link to share it with people who don't use the app.")}</p>
              <p className="form-actions"><PostButton to="" data={{ do: "share", id: current.id }} className="button small"><Icon name="share" /> {t("Make a link to share")}</PostButton></p>
            </>
          )}
          <details>
            <summary>{t("Rename or remove this list")}</summary>
            <Form className="form tip-form" keepScroll>
              <input type="hidden" name="do" value="list" /><input type="hidden" name="id" value={current.id} />
              <label>{t("Name")}<input name="name" maxLength={80} required defaultValue={current.name} /></label>
              <label className="full">{t("A line at the top (optional)")}<input name="intro" maxLength={300} defaultValue={current.intro} /></label>
              <div className="form-actions full">
                <button type="submit" className="button secondary small">{t("Save")}</button>
                <PostButton to="" data={{ do: "list_delete", id: current.id }} confirm={t("Remove the list “{name}”? Its places stay starred.", { name: current.name })} className="link danger">{t("Remove the list")}</PostButton>
              </div>
            </Form>
          </details>
        </section>
      )}

      {pins.length > 0 && (
        <WorldMap className="social-map st-map" ref={map} view={`${list}|${kind}|${been}`} closest={STREETS} group pins={pins} countries={[...new Set(shown.map((p) => p.country))]} selected={picked}
          onSelect={(key) => { setPicked(key); if (key) document.getElementById(`place-${key}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }}
          label={t("Map of your starred places")} />
      )}

      {shown.length > 0 ? (
        <>
          <p className="muted small">{tn("{n} place", "{n} places", shown.length)}{pins.length < shown.length && ` · ${tn("{n} without a pin", "{n} without a pin", shown.length - pins.length)}`}</p>
          <ul className="social-rows st-places">
            {shown.map((p) => (
              <PlaceCard key={p.id} place={p} picked={picked === String(p.id)}>
                {(p.recommended_by || p.private_note) && (
                  <p className="small st-private"><span className="tag">{t("Only you")}</span> {[p.recommended_by && t("Recommended by {name}", { name: p.recommended_by }), p.private_note].filter(Boolean).join(" · ")}</p>
                )}
                {(p.also?.length ?? 0) > 0 && <p className="small muted">{t("Also recommended by {names}", { names: joined(p.also!) })}</p>}
                {(p.adventures?.length ?? 0) > 0 && (
                  <p className="small st-private"><span className="tag">{t("Only you")}</span> {t("For the adventure:")}{" "}
                    {p.adventures!.map((a, i) => <span key={a.id}>{i > 0 && ", "}<a href={a.url}>{a.title}</a></span>)}
                  </p>
                )}
                {(p.lists?.length ?? 0) > 0 && <p className="small muted">{t("On: {lists}", { lists: lists.filter((l) => p.lists!.includes(l.id)).map((l) => l.name).join(", ") })}</p>}
                <p className="form-actions">
                  <button type="button" className="link" aria-expanded={open(p.id)} onClick={() => setEditing(open(p.id) ? null : { id: p.id, at: places })}>{t("Edit")}</button>
                  <PostButton to="" data={{ do: "place_delete", id: p.id }} confirm={t("Remove “{name}”?", { name: p.title })} className="link danger">{t("Remove")}</PostButton>
                </p>
                {open(p.id) && <PlaceForm place={p} lists={lists} kinds={kinds} countries={countries} />}
              </PlaceCard>
            ))}
          </ul>
        </>
      ) : <Empty>{places.length ? t("Nothing matches these filters.") : t("Nothing starred yet. Add the first place below.")}</Empty>}

      <details className="st-add" open={places.length === 0}>
        <summary>{t("Star a place")}</summary>
        {/* A new one each time something is added, so the form is empty again. */}
        <PlaceForm key={newest(places)} lists={lists} kinds={kinds} countries={countries} />
      </details>
      <details className="st-add">
        <summary>{t("Make a list")}</summary>
        <Form key={newest(lists)} className="form tip-form card" keepScroll>
          <input type="hidden" name="do" value="list" />
          <label>{t("Name")}<input name="name" maxLength={80} required placeholder={t("Cape Town")} /></label>
          <label className="full">{t("A line at the top (optional)")}<input name="intro" maxLength={300} /></label>
          <div className="form-actions full"><button type="submit" className="button secondary">{t("Make the list")}</button></div>
        </Form>
      </details>
      <p className="muted small"><T text="Places you've been to also show as tips to friends who can see where you've been, on <a>Where friends have been</a>." a={<a href={urls.tips} />} /></p>
    </div>
  );
}
