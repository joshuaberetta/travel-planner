import { Back } from "@/components/bits";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";
import { size } from "./types";

interface Props {
  title: string; missing: string[];
  documents: { id: number; label: string; files: number; chosen: boolean }[];
  limits: number[]; limit: number;
  built: { parts: { size: number; url: string }[]; left_out: { name: string; why: string }[]; zip: string } | null;
  urls: { back: string; self: string };
}

/** One PDF to send the insurer: a cover, an index and every original. */
export default function Packet({ title, missing, documents, limits, limit, built, urls }: Props) {
  return (
    <div className="narrow">
      <Back href={urls.back}>{title}</Back>
      <h1>{t("Packet")}</h1>
      <p className="lede">{t("One PDF with a cover page, a numbered index, your payments and every original, unaltered. You send it yourself: Vagemo never submits a claim.")}</p>
      {missing.length > 0 && (
        <section className="card claim-warning" aria-labelledby="packet-missing">
          <h2 id="packet-missing">{t("Still to sort out")}</h2>
          <ul className="claim-missing">{missing.map((m) => <li key={m}>{m}</li>)}</ul>
          <p className="small">{t("You can build the packet anyway.")}</p>
        </section>
      )}
      {documents.length === 0 ? <p className="empty">{t("No documents yet. Add them on the claim first.")}</p> : (
        <Form action={urls.self} method="get" className="card form">
          <input type="hidden" name="build" value="1" />
          <fieldset className="claim-pick">
            <legend>{t("What goes in")}</legend>
            {documents.map((d) => (
              <label key={d.id}><input type="checkbox" name="only" value={d.id} defaultChecked={d.chosen} /> {d.label}{d.files > 1 && <span className="muted small"> ({d.files})</span>}</label>
            ))}
          </fieldset>
          <p className="help">{t("Untick documents to make a second packet with only what the insurer asked for.")}</p>
          <p><label htmlFor="packet-limit">{t("Split for email")}</label>
            <select id="packet-limit" name="limit" defaultValue={String(limit || "")}>
              <option value="">{t("One file")}</option>
              {limits.map((mb) => <option key={mb} value={mb}>{t("Parts of up to {mb} MB", { mb })}</option>)}
            </select></p>
          <div className="form-actions"><button type="submit" className="button">{t("Build the packet")}</button></div>
        </Form>
      )}
      {built && (
        <section className="card" aria-labelledby="packet-built">
          <h2 id="packet-built">{t("Ready to download")}</h2>
          <ul className="claim-log">
            {built.parts.map((part, i) => (
              <li key={part.url}>
                <a href={part.url} download>{built.parts.length > 1 ? t("Part {n} of {total}", { n: i + 1, total: built.parts.length }) : t("The packet")}</a>
                <span className="muted small">{size(part.size)}</span>
              </li>
            ))}
          </ul>
          {built.left_out.length > 0 && (
            <>
              <p className="error small">{t("These are listed in the index but could not go in the PDF:")}</p>
              <ul className="small">{built.left_out.map((f) => <li key={f.name}>{f.name}: {f.why}</li>)}</ul>
            </>
          )}
          <p><a href={built.zip} download>{t("The originals as a zip")}</a></p>
          <p className="muted small">{t("The cover page is in English. It says it is your own summary and not an invoice.")}</p>
        </section>
      )}
    </div>
  );
}
