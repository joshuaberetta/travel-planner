/* My own part of a group trip: which days, my budget, emails. */
import { Field, Fields, FormErrors, type DjangoForm } from "@/components/Form";
import { FormActions } from "@/components/Money";
import { Back } from "@/components/bits";
import { Form } from "@/lib/router";
import "../../../styles/group.css";
import { T, t } from "../../../i18n";

interface Props { trip: { title: string; url: string }; form: DjangoForm; role_label: string; travels: boolean; assistant: boolean }

export default function Me({ trip, form, role_label, travels, assistant }: Props) {
  return (
    <div className="narrow">
      <Back href={trip.url}>{trip.title}</Back>
      <h1>{t("Your part of the trip")}</h1>
      <p className="lede"><T text="You're on this trip as: {role}." role={role_label.toLowerCase()} /></p>
      <Form className="card form">
        <FormErrors form={form} />
        {travels && (
          <>
            <h2>{t("When you join")}</h2>
            <Fields form={form} names={["join_start", "join_end"]} />
            <h2>{t("Your budget")}</h2>
            <Fields form={form} names={["budget_amount", "budget_currency"]} />
            <Field field={form.fields.budget_level} />
            <Field field={form.fields.budget_shared} />
          </>
        )}
        <h2>{t("Emails")}</h2>
        <Field field={form.fields.muted} />
        {assistant && (
          <>
            <h2>{t("The assistant")}</h2>
            <p className="muted small">{t("Anyone on the trip can write @Vagemo in the feed to ask the assistant something. It then reads the trip and the recent messages of members who agreed, and its answer is posted for everyone. Nothing you write is sent to it unless you agree here.")}</p>
            <Field field={form.fields.assistant_ok} />
          </>
        )}
        <FormActions cancel={trip.url} />
      </Form>
    </div>
  );
}
