import { Field, Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";

interface Props { heading: string; form: DjangoForm; cancel: string; delete_url: string | null }

export default function ExpenseForm({ heading, form, cancel, delete_url }: Props) {
  const f = form.fields;
  const some = (name: string, min: number) => (f[name]?.choices?.length ?? 0) >= min;
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Field field={f.description} />
        <Fields form={form} names={[
          "category", "date", "planned", "actual", "currency", "paid_by", "is_work", "claim",
          ...(some("trip", 2) ? ["trip"] : []), "stay", ...(some("booking", 2) ? ["booking"] : []),
        ]} />
        {some("split_with", 1) && <><Field field={f.split_with} /><Field field={f.settled_with} /></>}
        <Field field={f.notes} />
        <FormActions cancel={cancel} deleteUrl={delete_url} />
      </Form>
    </div>
  );
}
