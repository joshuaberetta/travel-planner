/* Edit one stop or task of a group trip. */
import { Field, Fields, FormErrors, PlacePicker, type DjangoForm } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";
import "../../../styles/group.css";
import { t } from "../../../i18n";

interface Props {
  heading: string; kind: "stop" | "task"; form: DjangoForm; cancel: string;
  delete: { to: string; do: string; id: number; ask: string };
}

export default function ItemForm({ heading, kind, form, cancel, delete: del }: Props) {
  return (
    <div className="narrow">
      <h1>{heading}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        {kind === "stop" ? (
          <>
            <PlacePicker form={form} label={t("Where")} />
            <Fields form={form} names={["start_date", "end_date", "date_precision"]} />
            <Field field={form.fields.notes} />
          </>
        ) : (
          <>
            <Field field={form.fields.title} />
            <Fields form={form} names={["assignee", "due"]} />
            <Field field={form.fields.notes} />
          </>
        )}
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={cancel}>{t("Cancel")}</a>
          <span className="spacer" />
          <PostButton to={del.to} data={{ do: del.do, id: del.id }} confirm={del.ask} keepScroll={false} className="link danger">{t("Delete")}</PostButton>
        </div>
      </Form>
    </div>
  );
}
