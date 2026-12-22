import { Field, Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";

interface Props { heading: string; form: DjangoForm; time_zones: string[]; cancel: string; delete_url: string | null }

export default function BookingForm({ heading, form, time_zones, cancel, delete_url }: Props) {
  const hasTrips = (form.fields.trip?.choices?.length ?? 0) > 1;
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Fields form={form} names={[
          "kind", "title", "provider", "reference", "origin", "destination", "starts_at", "start_tz", "ends_at", "end_tz",
          "seat", "link", "cost", "currency", "stay", ...(hasTrips ? ["trip"] : []),
        ]} />
        <Field field={form.fields.source} />
        <Field field={form.fields.notes} />
        {form.fields.shared_with_group && (
          <>
            <Field field={form.fields.shared_with_group} />
            <Field field={form.fields.travellers} />
          </>
        )}
        <datalist id="time-zones">{time_zones.map((z) => <option key={z} value={z} />)}</datalist>
        <FormActions cancel={cancel} deleteUrl={delete_url} />
      </Form>
    </div>
  );
}
