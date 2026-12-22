import { Form } from "@/lib/router";

/** "Delete this?" before anything is removed. */
export default function Confirm({ kind, label, warning, cancel }: { kind: string; label: string; warning: string; cancel: string }) {
  return (
    <>
      <h1>Delete {kind}?</h1>
      <Form className="card">
        <p>Delete <strong>{label}</strong>{kind === "stay" && " and its events"}? This cannot be undone.</p>
        {warning && <p><strong>{warning}</strong></p>}
        <div className="form-actions">
          <button type="submit" className="button danger">Delete</button>
          <a href={cancel}>Cancel</a>
        </div>
      </Form>
    </>
  );
}
