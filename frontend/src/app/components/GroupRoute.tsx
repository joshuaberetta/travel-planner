/* The Route tab of a group trip: the stops on a map and in order. */
import { useMemo, useState } from "react";
import { Field, Fields, FormErrors, PlacePicker, type DjangoForm } from "./Form";
import { Avatars, Fold, type Me, type Member, Section, useFormReset } from "./GroupBits";
import { Icon } from "./Icon";
import { type Arc, type Pin, WorldMap } from "./WorldMap";
import { Prose } from "./bits";
import { Form, PostButton } from "../lib/router";

export interface Stop {
  id: number; place: string; where: string; country: string; lat: number; lng: number; dates: string; rough: boolean;
  notes: string; going: number[]; everyone: boolean; me_going: boolean; by: string; edit_url: string | null;
  my_stay: { label: string; url: string } | null; has_dates: boolean;
}

interface Props {
  stops: Stop[]; members: Member[]; me: Me; to: string; form: DjangoForm | null;
  myStays: { id: number; label: string }[];
}

export function GroupRoute({ stops, members, me, to, form, myStays }: Props) {
  const byId = useMemo(() => new Map(members.map((m) => [m.id, m])), [members]);
  const pins: Pin[] = stops.map((s, i) => ({
    key: String(s.id), lng: s.lng, lat: s.lat, label: `${i + 1} · ${s.place}`, title: `Stop ${i + 1}: ${s.place}${s.dates ? `, ${s.dates}` : ""}`,
  }));
  const arcs: Arc[] = stops.slice(1).map((s, i) => ({
    key: `${stops[i].id}-${s.id}`, from: [stops[i].lng, stops[i].lat], to: [s.lng, s.lat],
    colour: "var(--accent)", tentative: s.rough || stops[i].rough || !s.has_dates,
  }));
  return (
    <>
      {stops.length > 0 && (
        <WorldMap className="mini-map g-map" label="Map of the route" pins={pins} arcs={arcs}
          countries={stops.map((s) => s.country).filter(Boolean)} />
      )}
      <Section title="Route" count={stops.length || undefined}>
        {stops.length === 0 && (
          <p className="empty">No stops yet. {me.can_post ? "Add the first place below, or suggest one under Ideas." : "The organiser hasn't added any."}</p>
        )}
        <ol className="g-stops">
          {stops.map((s, i) => (
            <li key={s.id} className="card g-stop">
              <span className="g-step" aria-hidden="true">{i + 1}</span>
              <div className="g-stop-main">
                <div className="g-stop-head">
                  <h3>{s.place}</h3>
                  <span className={s.dates ? "g-when" : "g-when muted"}>{s.dates || "Dates not set"}</span>
                </div>
                {s.where !== s.place && <div className="muted small">{s.where}</div>}
                <Prose text={s.notes} links className="small g-notes" />
                <div className="g-going">
                  <Avatars small people={s.going.map((id) => byId.get(id)).filter((m): m is Member => !!m)} />
                  <span className="small muted">{s.everyone ? "Everyone" : `${s.going.length} of ${members.filter((m) => m.role !== "viewer").length} going`}</span>
                </div>
                {me.can_post && (
                  <div className="g-stop-actions">
                    <PostButton to={to} data={{ do: "stop_going", id: s.id, going: s.me_going ? 0 : 1 }}
                      className={`chip${s.me_going ? " on" : ""}`} aria-pressed={s.me_going}>
                      <Icon name={s.me_going ? "tick" : "plus"} />{s.me_going ? "I'm going" : "Join this stop"}
                    </PostButton>
                    <MyPart s={s} to={to} myStays={myStays} />
                  </div>
                )}
              </div>
              {(s.edit_url || me.can_manage) && (
                <div className="g-stop-tools">
                  {me.can_manage && stops.length > 1 && (
                    <>
                      <PostButton to={to} data={{ do: "stop_move", id: s.id, direction: "up" }} className="g-tool" disabled={i === 0} aria-label={`Move ${s.place} earlier`}><Icon name="chevron" className="up" /></PostButton>
                      <PostButton to={to} data={{ do: "stop_move", id: s.id, direction: "down" }} className="g-tool" disabled={i === stops.length - 1} aria-label={`Move ${s.place} later`}><Icon name="chevron" className="down" /></PostButton>
                    </>
                  )}
                  {s.edit_url && <a className="g-tool" href={s.edit_url} aria-label={`Edit ${s.place}`}><Icon name="edit" /></a>}
                </div>
              )}
            </li>
          ))}
        </ol>
        {form && <AddStop form={form} to={to} first={stops.length === 0} />}
      </Section>
    </>
  );
}

/** My own stay for a stop: the one I linked, or the ways to make or link one. */
function MyPart({ s, to, myStays }: { s: Stop; to: string; myStays: { id: number; label: string }[] }) {
  const [linking, setLinking] = useState(false);
  if (s.my_stay) {
    return (
      <span className="small">
        In your plan: <a href={s.my_stay.url}>{s.my_stay.label}</a>{" "}
        <PostButton to={to} data={{ do: "stop_link", id: s.id }} className="link muted">unlink</PostButton>
      </span>
    );
  }
  if (!s.me_going) return null;
  if (linking) {
    return (
      <Form action={to} keepScroll className="inline-form g-link">
        <input type="hidden" name="do" value="stop_link" />
        <input type="hidden" name="id" value={s.id} />
        <select name="stay" required defaultValue="" aria-label={`A stay of yours for ${s.place}`}>
          <option value="" disabled>Which stay of yours…</option>
          {myStays.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
        </select>
        <button type="submit" className="button secondary small">Link</button>
        <button type="button" className="link muted small" onClick={() => setLinking(false)}>Cancel</button>
      </Form>
    );
  }
  return (
    <>
      {s.has_dates && (
        <PostButton to={to} data={{ do: "stop_stay", id: s.id }} className="chip" title="Makes a stay of your own with this place and these dates. Only you see it until you share it.">
          <Icon name="calendar" />Add to my plan
        </PostButton>
      )}
      {myStays.length > 0 && <button type="button" className="link small" onClick={() => setLinking(true)}>{s.has_dates ? "or link a stay I have" : "Link a stay I have"}</button>}
    </>
  );
}

function AddStop({ form, to, first }: { form: DjangoForm; to: string; first: boolean }) {
  const reset = useFormReset(form);
  const wrong = form.errors.length > 0 || Object.values(form.fields).some((f) => f.errors.length > 0);
  return (
    <Fold label="Add a stop" open={first || wrong}>
      <Form action={to} keepScroll className="form" {...reset}>
        <input type="hidden" name="do" value="stop_add" />
        <FormErrors form={form} />
        <PlacePicker form={form} label="Where" />
        <Fields form={form} names={["start_date", "end_date", "date_precision"]} />
        <Field field={form.fields.notes} />
        <div className="form-actions"><button type="submit" className="button">Add stop</button></div>
      </Form>
    </Fold>
  );
}
