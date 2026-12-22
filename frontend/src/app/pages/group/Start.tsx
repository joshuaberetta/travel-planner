/* The step before a private trip becomes a group trip: exactly what the
   people you invite will see, and what stays yours. */
import { Field, FormErrors, type DjangoForm } from "@/components/Form";
import { Icon } from "@/components/Icon";
import { Back, Locked } from "@/components/bits";
import { Form } from "@/lib/router";
import "../../../styles/group.css";
import { T, t } from "../../../i18n";

interface Props {
  trip: { title: string; url: string };
  sees: string[]; never: string[]; stays: string[]; has_notes: boolean; allowed: boolean; max: number; form: DjangoForm;
}

export default function Start({ trip, sees, never, stays, has_notes, allowed, max, form }: Props) {
  return (
    <div className="narrow group-trip">
      <Back href={trip.url}>{trip.title}</Back>
      <h1><T text="Plan “{title}” with others" title={trip.title} /></h1>
      <p className="lede"><T text="A group trip has a shared route, tasks, ideas and a feed. Up to {max} people; joining is free for them." max={max} /></p>
      <div className="g-sees">
        <div className="card">
          <h2><Icon name="people" />{" "}{t("People you invite will see")}</h2>
          <ul>{sees.map((s) => <li key={s}>{s}</li>)}</ul>
        </div>
        <div className="card">
          <h2><Icon name="shield" />{" "}{t("They will never see")}</h2>
          <ul>{never.map((s) => <li key={s}>{s}</li>)}</ul>
          {has_notes && <p className="small muted">{t("This trip has notes. They stay private.")}</p>}
        </div>
      </div>
      {allowed ? (
        <Form className="card form">
          <FormErrors form={form} />
          {stays.length > 0 && (
            <Field field={form.fields.copy_stays}>
              <T text="Adds {places} as stops, with their dates only. Your stays themselves stay yours." places={stays.join(", ")} />
            </Field>
          )}
          <Field field={form.fields.understood} />
          <div className="form-actions">
            <button type="submit" className="button">{t("Make it a group trip")}</button>
            <a href={trip.url}>{t("Not now")}</a>
          </div>
          <p className="muted small">{t("Nobody sees anything until you invite them, and you can make the trip private again at any time.")}</p>
        </Form>
      ) : <Locked>{t("Starting a group trip is part of Plus. Joining one is free.")}</Locked>}
    </div>
  );
}
