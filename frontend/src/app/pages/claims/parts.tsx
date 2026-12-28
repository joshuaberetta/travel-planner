import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";
import { ACCEPT, type Item, size } from "./types";

const STATE = (): Record<Item["state"], string> => ({
  missing: t("Missing"), incomplete: t("Incomplete"), complete: t("Complete"), skipped: t("Skipped"),
});
const SOURCE = (): Record<string, string> => ({
  policy: t("from the policy"), staff: t("asked for by claims staff"), advice: t("our advice"),
});

/** One document the claim needs: its files, what it says, and what is wrong. */
export function ItemCard({ item, to, upload, clinic }: { item: Item; to: string; upload: string; clinic?: boolean }) {
  const back = clinic ? "clinic" : "";
  return (
    <div className={`claim-item is-${item.state}`}>
      <div className="claim-item-head">
        <strong>{item.label}</strong>
        <span className={`pill claim-${item.state}`}>{STATE()[item.state]}</span>
      </div>
      {item.hint && <p className="muted small">{item.hint}</p>}
      {item.problems.map((p) => <p key={p} className="error small">{p}</p>)}
      {item.prompts.map((p) => <p key={p} className="claim-prompt small">{p}</p>)}
      {item.outdated && <p className="small"><PostButton className="link" to={to} data={{ do: "current", id: item.id, back }}>{t("This report already takes the results into account")}</PostButton></p>}
      {item.files.length > 0 && (
        <ul className="receipt-files">
          {item.files.map((f) => (
            <li key={f.code}>
              <a href={f.url} target="_blank" rel="noreferrer">{f.name}</a> <span className="muted small">{size(f.size)}</span>
              <PostButton className="link" to={to} data={{ do: "file_remove", code: f.code, back }} danger confirm={t("Delete “{name}”? It can't be brought back.", { name: f.name })}>{t("Delete")}</PostButton>
            </li>
          ))}
        </ul>
      )}
      {item.state !== "skipped" && (
        <Form action={upload} encType="multipart/form-data" native className="claim-upload">
          <input type="hidden" name="id" value={item.id} />
          <input type="hidden" name="back" value={back} />
          <input type="file" name="files" accept={ACCEPT} multiple required aria-label={t("Files for {what}", { what: item.label })} />
          <button type="submit" className="button secondary">{clinic ? t("Add photo") : t("Add")}</button>
        </Form>
      )}
      {item.files.length > 0 && (item.questions.length > 0 || item.dated) && (
        <details open={item.state === "incomplete"}>
          <summary>{t("What does it say?")}</summary>
          <Form action={to} keepScroll className="claim-questions">
            <input type="hidden" name="do" value="answer" />
            <input type="hidden" name="id" value={item.id} />
            <input type="hidden" name="back" value={back} />
            {item.dated && (
              <p><label htmlFor={`date-${item.id}`}>{t("Date on the document")}</label>
                <input id={`date-${item.id}`} name="document_date" type="date" defaultValue={item.date} /></p>
            )}
            {item.questions.map((q) => (
              <fieldset key={q.key} className="claim-question">
                <legend>{q.text} <span className="muted small">({SOURCE()[q.source] ?? q.source})</span></legend>
                <label><input type="radio" name={q.key} value="yes" defaultChecked={q.answer === "yes"} /> {t("Yes")}</label>
                <label><input type="radio" name={q.key} value="no" defaultChecked={q.answer === "no"} /> {t("No")}</label>
              </fieldset>
            ))}
            <div className="form-actions"><button type="submit" className="button secondary">{t("Save")}</button></div>
          </Form>
        </details>
      )}
      {!clinic && (
        <p className="small">
          {item.state === "skipped"
            ? <PostButton className="link" to={to} data={{ do: "unskip", id: item.id }}>{t("Needed after all")}</PostButton>
            : <PostButton className="link" to={to} data={{ do: "skip", id: item.id }} danger confirm={item.own ? t("Remove this from the list, with its files?") : undefined}>{item.own ? t("Remove") : t("Not needed for this claim")}</PostButton>}
        </p>
      )}
    </div>
  );
}
