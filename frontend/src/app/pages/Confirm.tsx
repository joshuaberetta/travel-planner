import { Form } from "@/lib/router";
import { T, t } from "../../i18n";

// What the change history can put back.
const UNDOABLE = ["stay", "event", "booking", "expense"];

/** "Delete this?" before anything is removed. */
export default function Confirm({ heading, kind, label, warning, note, cancel }: { heading: string; kind: string; label: string; warning: string; note: string; cancel: string }) {
  return (
    <>
      <h1>{heading}</h1>
      <Form className="card">
        <p>{kind === "stay"
          ? <T text="Delete <strong>{label}</strong> and its events?" strong={<strong />} label={label} />
          : <T text="Delete <strong>{label}</strong>?" strong={<strong />} label={label} />}{" "}
          {UNDOABLE.includes(kind)
            ? <T text="You can put it back from <a>Recent changes</a> on your profile." a={<a href="/profile/#changes" />} />
            : t("This cannot be undone.")}</p>
        {warning && <p><strong>{warning}</strong></p>}
        {note && <p>{note}</p>}
        <div className="form-actions">
          <button type="submit" className="button danger">{t("Delete")}</button>
          <a href={cancel}>{t("Cancel")}</a>
        </div>
      </Form>
    </>
  );
}
