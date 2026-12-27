import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

interface List { list: "check" | "ask"; lines: string[]; suggested: string[] }
interface Props { lists: List[]; request_text: string; most: number }

function Part({ part, most }: { part: List; most: number }) {
  const check = part.list === "check";
  const id = `stay-${part.list}`;
  return (
    <section className="card" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>{check ? t("Must check") : t("Ask for when booking")}</h2>
      <p className="muted small">
        {check
          ? t("What has to be looked into before a place is chosen. Each place then shows what was found, with where it was read, or that nobody has checked yet.")
          : t("What to ask the place for once you book. Nothing is sent for you.")}
      </p>
      {part.lines.length > 0 && (
        <ul className="stay-lines">
          {part.lines.map((line) => (
            <li key={line}>
              <span>{line}</span>
              <PostButton to="/todo/places-to-stay/" data={{ do: "remove", list: part.list, line }} className="link small">{t("Take off")}</PostButton>
            </li>
          ))}
        </ul>
      )}
      {part.lines.length < most && (
        <Form action="/todo/places-to-stay/" className="form">
          <input type="hidden" name="do" value="add" />
          <input type="hidden" name="list" value={part.list} />
          {part.suggested.length > 0 && (
            <fieldset className="suggest">
              <legend>{t("Pick any that fit")}</legend>
              {part.suggested.map((s) => <label key={s} className="suggest-chip"><input type="checkbox" name="line" value={s} /><span>{s}</span></label>)}
            </fieldset>
          )}
          <p><label htmlFor={id}>{t("Or in your own words")}</label>
            <input id={id} type="text" name="line" maxLength={120} autoComplete="off" /></p>
          <div className="form-actions"><button type="submit" className="button small">{t("Add")}</button></div>
        </Form>
      )}
    </section>
  );
}

/** What you look for in a place to stay: yours alone, with no reasons asked. */
export default function StayPrefs({ lists, request_text, most }: Props) {
  return (
    <div className="narrow">
      <Back href="/todo/details/">{t("Travel details")}</Back>
      <h1>{t("Places to stay")}</h1>
      <p className="lede">{t("What you look for in a hotel, flat or other place to stay. An assistant you connect reads these before it researches or records one.")}</p>
      <p className="muted small">{t("Private: never shown to followers, on shared pages or to a booking agent's link. You don't need to say why.")}</p>
      {lists.map((part) => <Part key={part.list} part={part} most={most} />)}
      {request_text && (
        <section className="card" aria-labelledby="stay-note-h">
          <h2 id="stay-note-h">{t("A note to send the place")}</h2>
          <textarea className="stay-note" readOnly rows={Math.min(8, request_text.split("\n").length + 1)} value={request_text} aria-labelledby="stay-note-h" onFocus={(e) => e.currentTarget.select()} />
          <div className="form-actions">
            <button type="button" className="button small secondary" onClick={() => { void navigator.clipboard?.writeText(request_text); }}>{t("Copy")}</button>
          </div>
        </section>
      )}
    </div>
  );
}
