/* Add an event you know of, or host a meetup. */
import { Field, Fields, FormErrors, HiddenFields, PlacePicker, type DjangoForm } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Props { heading: string; meetup: boolean; form: DjangoForm; cancel: string }

export default function WhatsOnForm({ heading, meetup, form, cancel }: Props) {
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <p className="muted">
        {meetup
          ? t("An open invitation: coffee, a walk, a climb, a game. People who are in town see it with your name and say they're in. Choose somewhere public.")
          : t("Something you know is on. Everyone looking at that place sees it, with your link.")}
      </p>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        {meetup ? <input type="hidden" name="kind" value="meetup" /> : <Field field={form.fields.kind} />}
        <Field field={form.fields.title} />
        <PlacePicker form={form} label={meetup ? t("Where to meet (a café, a square, a trailhead)") : t("Where (the venue, or the city)")} />
        <Fields form={form} names={meetup ? ["starts", "time"] : ["starts", "ends"]} />
        {!meetup && <Fields form={form} names={["time", "price"]} />}
        <Field field={form.fields.summary} />
        <Field field={form.fields.url} />
        {!meetup && <Field field={form.fields.organiser} />}
        {meetup && <Field field={form.fields.audience} />}
        <FormActions cancel={cancel} />
      </Form>
    </div>
  );
}
