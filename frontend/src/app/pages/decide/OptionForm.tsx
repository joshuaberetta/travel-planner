import { Back, DeleteButton, plural } from "@/components/bits";
import type { DecisionHead, Option } from "@/components/DecideTypes";
import { type DjangoForm, Field, Fields, FormErrors, HiddenFields, PlacePicker } from "@/components/Form";
import { Icon } from "@/components/Icon";
import { Form, PostButton } from "@/lib/router";

interface Props { decision: DecisionHead; form: DjangoForm; option: Option | null; stop_form: DjangoForm | null; cancel: string; heading: string }

export default function OptionForm({ decision, form, option, stop_form, cancel, heading }: Props) {
  const base = option ? `${decision.url}options/${option.id}/` : "";
  const nights = option?.stops.reduce((n, s) => n + s.nights, 0) ?? 0;
  return (
    <div className="decide">
      <Back href={cancel}>{decision.title}</Back>
      <h1>{heading}</h1>
      {option?.based_on && <p className="lede">A variant of <a href={`${decision.url}?option=${option.based_on.id}`}>{option.based_on.title}</a>. Change what differs; the original stays as it is.</p>}
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Fields form={form} names={["title", "cost"]} />
        <Field field={form.fields.notes} />
        <div className="form-actions">
          <button type="submit" className="button">{option ? "Save" : "Add and choose its stops"}</button>
          <a href={cancel}>{option ? "Done" : "Cancel"}</a>
        </div>
      </Form>

      {option && stop_form && (
        <section className="card" aria-labelledby="stops-h">
          <h2 id="stops-h">Stops, in order</h2>
          <p className="muted small">{decision.dates}. {option.stops.length ? `${plural(nights, "night")} so far.` : "Add the places you would stay, in the order you would visit them."} Dates follow from the order and the nights.</p>
          {option.stops.length > 0 && (
            <ol className="stops-edit">
              {option.stops.map((s, i) => (
                <li key={s.id}>
                  <span className="stops-n" aria-hidden="true">{i + 1}</span>
                  <span className="stops-what"><strong>{s.place.name}</strong>{s.place.country && <small className="muted"> {s.place.country}</small>}
                    <small className="muted">{s.dates}{s.pinned && " · fixed dates"}</small></span>
                  {!s.pinned && (
                    <Form action={`${base}stops/${s.id}/nights/`} keepScroll className="stops-nights">
                      <label><span className="sr">Nights in {s.place.name}</span>
                        <input type="number" name="nights" min={1} max={366} defaultValue={s.given_nights ?? ""} placeholder={String(s.nights)} /></label>
                      <span className="muted small">nights</span>
                      <button type="submit" className="button secondary small">Set</button>
                    </Form>
                  )}
                  <span className="stops-move">
                    <PostButton to={`${base}stops/${s.id}/up/`} className="icon-button" disabled={i === 0} aria-label={`Move ${s.place.name} earlier`} title="Earlier"><Icon name="chevron" className="up" /></PostButton>
                    <PostButton to={`${base}stops/${s.id}/down/`} className="icon-button" disabled={i === option.stops.length - 1} aria-label={`Move ${s.place.name} later`} title="Later"><Icon name="chevron" className="down" /></PostButton>
                    <PostButton to={`${base}stops/${s.id}/remove/`} className="icon-button" aria-label={`Remove ${s.place.name}`} title="Remove"><Icon name="close" /></PostButton>
                  </span>
                </li>
              ))}
            </ol>
          )}
          <Form action={`${base}stops/add/`} keepScroll className="form stop-add">
            <h3>Add a stop</h3>
            <FormErrors form={stop_form} />
            <PlacePicker form={stop_form} label="Place" />
            <Fields form={stop_form} names={["nights"]} />
            <details className="past">
              <summary>These dates are fixed</summary>
              <Fields form={stop_form} names={["start_date", "end_date"]} />
              <Field field={stop_form.fields.pinned} />
            </details>
            <div className="form-actions"><button type="submit" className="button secondary">Add stop</button></div>
          </Form>
        </section>
      )}
      {option && (
        <p className="decide-danger">
          <DeleteButton to={`${base}delete/`} ask={`Remove “${option.title}” from this decision? You can get it back from the history.`} label="Remove this option" next={decision.url} />
        </p>
      )}
    </div>
  );
}
