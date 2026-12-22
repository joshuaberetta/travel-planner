import { Field, FormErrors, GroupLevels, type DjangoForm, type GroupLevel, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";

interface Props { heading: string; form: DjangoForm; groups: GroupLevel[]; group_levels: [string, string][]; cancel: string }

export default function TripForm({ heading, form, groups, group_levels, cancel }: Props) {
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <Field field={form.fields.title} />
        <Field field={form.fields.notes} />
        <GroupLevels groups={groups} levels={group_levels} trip />
        <FormActions cancel={cancel} />
      </Form>
    </div>
  );
}
