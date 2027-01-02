import { Field, FormErrors, GroupLevels, type DjangoForm, type GroupLevel, HiddenFields } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";
import { StayPicks, type StayPick } from "./StayPicks";

interface Props { heading: string; form: DjangoForm; groups: GroupLevel[]; group_levels: [string, string][]; cancel: string; stays?: StayPick[]; seen?: string }

export default function TripForm({ heading, form, groups, group_levels, cancel, stays = [], seen = "" }: Props) {
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <input type="hidden" name="seen" value={seen} />
        <Field field={form.fields.title} />
        {stays.length > 0 && (
          <fieldset className="field">
            <legend>{t("Stays in this trip")}</legend>
            <StayPicks stays={stays} />
          </fieldset>
        )}
        <Field field={form.fields.notes} />
        <GroupLevels groups={groups} levels={group_levels} trip />
        <FormActions cancel={cancel} />
      </Form>
    </div>
  );
}
