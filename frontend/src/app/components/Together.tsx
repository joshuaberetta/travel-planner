/* A stay or trip edited with a travel partner: what its owner sees of that,
   what the partner can do, and the note that only the reader has. */
import { Form, PostButton } from "@/lib/router";
import { t, T } from "../../i18n";
import { here } from "./bits";

export interface TogetherData {
  act: string;
  with: { id: number; name: string; suggested: boolean }[];
  offer: { name: string; url: string }[];
}
export interface OwnNoteData { text: string; save: string }

export const costsNote = () => t("Costs, budgets and receipts are never shown to a partner, nor are documents you don't share.");

/** On the owner's own page of the item. */
export function Together({ data, kind, id, remove }: { data: TogetherData; kind: "stay" | "trip"; id: number; remove: string }) {
  const item = { kind, item: id, next: here() };
  return (
    <section className="card together">
      {data.with.map((p) => (
        <div key={p.id}>
          <div className="card-head">
            <strong><T text="Edited together with {name}" name={p.name} /></strong>
            <PostButton to={data.act} data={{ do: "stop", id: p.id, ...item }} className="link"
              confirm={t("Stop editing this together? {name} can't see or change it any more by being your partner. What they added stays here.", { name: p.name })}>{t("Stop")}</PostButton>
          </div>
          {p.suggested && (
            <p className="together-ask">
              {t("{name} suggests deleting this.", { name: p.name })}{" "}
              <a className="danger" href={remove}>{t("Delete")}</a>{" · "}
              <PostButton to={data.act} data={{ do: "keep", ...item }} className="link">{t("Keep it")}</PostButton>
            </p>
          )}
        </div>
      ))}
      {data.with.length > 0 && <p className="muted small">{costsNote()} {kind === "stay" && t("An event you mark “Only me” stays hidden too.")}</p>}
      {data.offer.map((p) => <a key={p.url} className="button secondary small" href={p.url}>{t("Edit this with {name}", { name: p.name })}</a>)}
    </section>
  );
}

/** On the partner's page of the item. */
export function SuggestDelete({ to, name, suggested, data }: { to: string; name: string; suggested: boolean; data?: Record<string, string> }) {
  return suggested
    ? <span className="muted small">{t("You suggested deleting this.")}{" "}<PostButton to={to} data={{ ...data, on: "" }} className="link">{t("Take this back")}</PostButton></span>
    : <PostButton to={to} data={{ ...data, on: "1" }} className="link" confirm={t("Suggest deleting this? Only {name} can delete it. They are told that you suggest it.", { name })}>{t("Suggest deleting")}</PostButton>;
}

export function OwnNote({ text, save, data }: OwnNoteData & { data?: Record<string, string> }) {
  return (
    <details className="card own-note" open={Boolean(text)}>
      <summary>{t("Just for me")}</summary>
      <Form action={save} keepScroll className="form">
        {data && Object.entries(data).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
        <textarea key={text} name="text" rows={3} maxLength={5000} defaultValue={text} aria-label={t("Just for me")} dir="auto" />
        <div className="form-actions"><button type="submit" className="button secondary small">{t("Save")}</button><span className="muted small">{t("Nobody else ever sees this note, not even a travel partner.")}</span></div>
      </Form>
    </details>
  );
}
