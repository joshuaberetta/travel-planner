import { Form } from "@/lib/router";
import { T, t } from "../../i18n";

/** "Delete this?" before anything is removed. */
export default function Confirm({ heading, kind, label, warning, cancel }: { heading: string; kind: string; label: string; warning: string; cancel: string }) {
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card">
        <p>{kind === "stay"
          ? <T text="Delete <strong>{label}</strong> and its events? This cannot be undone." strong={<strong />} label={label} />
          : <T text="Delete <strong>{label}</strong>? This cannot be undone." strong={<strong />} label={label} />}</p>
        {warning && <p><strong>{warning}</strong></p>}
        <div className="form-actions">
          <button type="submit" className="button danger">{t("Delete")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
    </>
  );
}
