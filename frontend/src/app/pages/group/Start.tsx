/* The step before a private trip becomes a group trip: exactly what the
   people you invite will see, and what stays yours. */
import { Field, FormErrors, type DjangoForm } from "@/components/Form";
import { Icon } from "@/components/Icon";
import { Back, Locked } from "@/components/bits";
import { Form } from "@/lib/router";
import "../../../styles/group.css";

interface Props {
  trip: { title: string; url: string };
  sees: string[]; never: string[]; stays: string[]; has_notes: boolean; allowed: boolean; max: number; form: DjangoForm;
}

export default function Start({ trip, sees, never, stays, has_notes, allowed, max, form }: Props) {
  return (
    <div className="narrow group-trip">
      <Back href={trip.url}>{trip.title}</Back>
      <h1>Plan “{trip.title}” with others</h1>
      <p className="lede">A group trip has a shared route, tasks, ideas and a feed. Up to {max} people; joining is free for them.</p>
      <div className="g-sees">
        <div className="card">
          <h2><Icon name="people" /> People you invite will see</h2>
          <ul>{sees.map((s) => <li key={s}>{s}</li>)}</ul>
        </div>
        <div className="card">
          <h2><Icon name="shield" /> They will never see</h2>
          <ul>{never.map((s) => <li key={s}>{s}</li>)}</ul>
          {has_notes && <p className="small muted">This trip has notes. They stay private.</p>}
        </div>
      </div>
      {allowed ? (
        <Form className="card form">
          <FormErrors form={form} />
          {stays.length > 0 && (
            <Field field={form.fields.copy_stays}>
              Adds {stays.join(", ")} as stops, with their dates only. Your stays themselves stay yours.
            </Field>
          )}
          <Field field={form.fields.understood} />
          <div className="form-actions">
            <button type="submit" className="button">Make it a group trip</button>
            <a href={trip.url}>Not now</a>
          </div>
          <p className="muted small">Nobody sees anything until you invite them, and you can make the trip private again at any time.</p>
        </Form>
      ) : <Locked>Starting a group trip is part of Plus. Joining one is free.</Locked>}
    </div>
  );
}
