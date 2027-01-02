/* Django forms, drawn by React. The server describes each field
   (travel/forms_json.py); values are posted back as an ordinary form. */
import { CurrencySelect } from "./CurrencySelect";
import { FEW, PeopleField } from "./PeopleField";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { FieldData, FormData_ } from "../types";
import { LogoMark } from "./LogoMark";
import { T, t } from "../../i18n";

export type DjangoForm = FormData_ & { place?: { display: string; required: boolean } };

export function FormErrors({ form }: { form: Pick<FormData_, "errors"> }) {
  if (!form.errors.length) return null;
  return <div className="error box" role="alert">{form.errors.map((e) => <p key={e}>{e}</p>)}</div>;
}

/** Shown when what was sent looks like an expense already entered: nothing was
 *  saved, and sending the form again (it now carries the go-ahead) keeps both. */
export function AlreadyEntered({ items }: { items?: string[] }) {
  const box = useRef<HTMLDivElement>(null);
  const shown = Boolean(items?.length);
  // The page opens at its top after a save that was held back: bring the reason into view.
  useEffect(() => { if (shown) box.current?.scrollIntoView({ block: "center" }); }, [shown]);
  if (!items?.length) return null;
  return (
    <div className="error box" role="alert" ref={box}>
      <input type="hidden" name="confirm_duplicate" value="1" />
      <p><strong>{t("This looks like one already entered:")}</strong></p>
      <ul>{items.map((line) => <li key={line}>{line}</li>)}</ul>
      <p>{t("Nothing was saved. If it is another expense, save again to keep both.")}</p>
    </div>
  );
}

export const MARKS_HINT = () => t("**bold**, - list and links work here.");

/** One field: label, control, help and errors. `children` replaces the help text. */
export function Field({ field, label, children }: { field: FieldData | undefined; label?: string; children?: ReactNode }) {
  const id = useId();
  // The answer the field was changed after. Another answer brings its own complaints.
  const [changedAfter, setChangedAfter] = useState<FieldData | null>(null);
  if (!field) return null;
  if (field.type === "hidden") return <input type="hidden" name={field.html_name} defaultValue={String(field.value ?? "")} />;
  // The longer notes, shown with the marks in Markdown.tsx.
  const help = children ?? (field.help || (field.type === "textarea" && /(^|-)(notes|detail)$/.test(field.html_name) ? MARKS_HINT() : ""));
  const describe = help || field.errors.length ? `${id}-help` : undefined;
  const text = label ?? field.label;
  const many = field.type === "checkboxes" || field.type === "radio";
  // The server's complaint is about what was sent: once the field is changed it no longer applies.
  const errors = changedAfter === field ? [] : field.errors;
  const fix = errors.length ? () => setChangedAfter(field) : undefined;
  const classes = `field${errors.length ? " has-error" : ""}${many || field.type === "checkbox" ? " checks" : ""}`;
  const notes = (
    <span id={describe}>
      {help && <small className="muted">{help}</small>}
      {errors.map((e) => <small key={e} className="error">{e}</small>)}
    </span>
  );
  if (field.type === "checkbox") {
    return (
      <div className={classes} onChange={fix}>
        <label className="check" htmlFor={id}>
          <input type="checkbox" id={id} name={field.html_name} defaultChecked={field.value === true} aria-describedby={describe} /> {text}
        </label>
        {notes}
      </div>
    );
  }
  if (field.picker === "people" && field.choices && field.choices.length > FEW) {
    return (
      <PeopleField legend={text} name={field.html_name} choices={field.choices} value={(field.value as string[]) ?? []} required={field.required} className={classes}>
        {notes}
      </PeopleField>
    );
  }
  if (many) {
    const picked = new Set(Array.isArray(field.value) ? field.value : [String(field.value ?? "")]);
    return (
      <fieldset className={classes} onChange={fix}>
        <legend>{text}{field.required && " *"}</legend>
        <div>
          {field.choices!.map(([value, name]) => (
            <label key={value} className="check">
              <input type={field.type === "radio" ? "radio" : "checkbox"} name={field.html_name} value={value}
                defaultChecked={picked.has(value)} /> {name}
            </label>
          ))}
        </div>
        {notes}
      </fieldset>
    );
  }
  return (
    <div className={classes} onChange={fix}>
      <label htmlFor={id}>{text}{field.required && " *"}</label>
      {field.picker === "countries" && field.choices
        ? <CountryPicker field={field} id={id} describedBy={describe} onPick={fix} />
        : <Control field={field} id={id} describedBy={describe} invalid={errors.length > 0} />}
      {notes}
    </div>
  );
}

const INPUT: Partial<Record<FieldData["type"], string>> = {
  text: "text", number: "number", date: "date", datetime: "datetime-local", time: "time", email: "email", url: "url",
  password: "password", colour: "color",
};

/** Countries picked by name and posted as their two-letter codes, e.g. "ZA, GB". */
function CountryPicker({ field, id, describedBy, onPick }: { field: FieldData; id: string; describedBy?: string; onPick?: () => void }) {
  const names = new Map(field.choices);
  const [codes, setCodes] = useState(() => String(field.value ?? "").replace(/,/g, " ").toUpperCase().split(/\s+/).filter(Boolean));
  const set = (next: string[]) => { setCodes(next); onPick?.(); };
  return (
    <div className="country-picker">
      <input type="hidden" name={field.html_name} value={codes.join(", ")} />
      {codes.map((code) => (
        <button type="button" key={code} className="chip on" onClick={() => set(codes.filter((c) => c !== code))}
          aria-label={t("Remove {name}", { name: names.get(code) ?? code })}>
          {names.get(code) ?? code} <span aria-hidden="true">×</span>
        </button>
      ))}
      <select id={id} value="" aria-describedby={describedBy} onChange={(ev) => { if (ev.target.value) set([...codes, ev.target.value]); }}>
        <option value="">{codes.length ? t("Add another…") : t("Choose a country…")}</option>
        {field.choices!.filter(([code]) => !codes.includes(code)).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
      </select>
    </div>
  );
}

function Control({ field, id, describedBy, invalid }: { field: FieldData; id: string; describedBy?: string; invalid: boolean }) {
  const common = {
    id, name: field.html_name, required: field.required, "aria-describedby": describedBy,
    "aria-invalid": invalid ? true : undefined,
  } as const;
  const { rows, maxlength, ...attrs } = field.attrs as Record<string, string | number | undefined>;
  if (field.type === "textarea") {
    return <textarea {...common} rows={Number(rows) || 3} maxLength={maxlength as number | undefined} defaultValue={String(field.value ?? "")} />;
  }
  if (field.picker === "currency") {
    return <CurrencySelect {...common} optional={!field.required} defaultValue={String(field.value ?? "")} />;
  }
  if (field.type === "select" || field.type === "multiselect") {
    return (
      <select {...common} multiple={field.type === "multiselect"} defaultValue={field.value as string | string[]}>
        {field.choices!.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select>
    );
  }
  return (
    <input {...common} {...attrs} type={INPUT[field.type] ?? "text"} maxLength={maxlength as number | undefined}
      step={field.type === "number" ? (attrs.step ?? "any") : undefined} defaultValue={String(field.value ?? "")} />
  );
}

/** Several fields side by side where there's room. Names that the form doesn't have are skipped. */
export function Fields({ form, names, grid = true }: { form: FormData_; names: string[]; grid?: boolean }) {
  const shown = names.filter((n) => form.fields[n]);
  if (!shown.length) return null;
  const fields = shown.map((n) => <Field key={n} field={form.fields[n]} />);
  return grid ? <div className="form-grid">{fields}</div> : <>{fields}</>;
}

/** Fields the form has that the page didn't place by name: hidden ones, so nothing is dropped. */
export function HiddenFields({ form }: { form: FormData_ }) {
  return <>{form.order.filter((n) => form.fields[n].type === "hidden" && !n.startsWith("place_")).map((n) => <Field key={n} field={form.fields[n]} />)}</>;
}

interface Credit { text: string; url: string; data: string; data_url: string }
interface Found {
  place_id: number | null; mine?: boolean; name: string; city: string; country: string; lat: number; lng: number;
  source: string; source_id: string; detail: string;
}
const PLACE_KEYS = ["id", "name", "city", "country", "lat", "lng", "source", "source_id"] as const;

/** Search for a place and pick one. The choice travels in hidden fields, as the server's form expects. */
export function PlacePicker({ form, label = t("Place") }: { form: DjangoForm; label?: string }) {
  const id = useId();
  const name = (key: string) => (form.prefix ? `${form.prefix}-place_${key}` : `place_${key}`);
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(PLACE_KEYS.map((k) => [k, String(form.fields[`place_${k}`]?.value ?? "")])));
  const [display, setDisplay] = useState(form.place?.display ?? "");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Found[] | null>(null);
  const [state, setState] = useState<"idle" | "searching" | "failed" | "down" | "out">("idle");
  const [credit, setCredit] = useState<Credit | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const q = query.trim();
    if (!q) { setResults(null); setState("idle"); return; }
    const stop = new AbortController();
    const timer = setTimeout(async () => {
      setState("searching");
      try {
        const r = await fetch(`/places/search/?q=${encodeURIComponent(q)}`, { signal: stop.signal, credentials: "same-origin" });
        if (!r.ok) throw new Error(String(r.status));
        const found = (await r.json()) as { results: Found[]; failed?: boolean; long?: boolean; credit?: Credit };
        setResults(found.results);
        setCredit(found.credit ?? null);
        // The lookup service not answering is not "no matches": say which.
        setState(found.failed ? (found.long ? "out" : "down") : "idle");
      } catch (err) {
        if ((err as Error).name !== "AbortError") setState("failed");
      }
    }, 350);
    return () => { clearTimeout(timer); stop.abort(); };
  }, [query]);

  const pick = (p: Found | null) => {
    setValues(p ? {
      id: String(p.place_id ?? ""), name: p.name, city: p.city, country: p.country,
      lat: String(p.lat), lng: String(p.lng), source: p.source, source_id: p.source_id,
    } : Object.fromEntries(PLACE_KEYS.map((k) => [k, ""])));
    setDisplay(p ? [p.name, p.city !== p.name ? p.city : "", p.country].filter(Boolean).join(", ") : "");
    setQuery("");
    setResults(null);
    if (!p) setTimeout(() => input.current?.focus());
  };

  return (
    <div className="field place-picker">
      <label htmlFor={id}>{label}{form.place?.required && " *"}</label>
      {display ? (
        <div className="place-chosen">
          <span>{display}</span>{" "}
          <button type="button" className="link" onClick={() => pick(null)}>{t("change")}</button>
        </div>
      ) : (
        <>
          <input type="search" id={id} ref={input} autoComplete="off" value={query}
            required={!!form.place?.required}
            onInvalid={(ev) => ev.currentTarget.setCustomValidity(t("Search for a place and pick one from the list."))}
            onInput={(ev) => ev.currentTarget.setCustomValidity("")}
            placeholder={t("Search a city, venue or address…")}
            role="combobox" aria-expanded={!!results?.length} aria-controls={`${id}-results`} aria-autocomplete="list"
            onChange={(ev) => setQuery(ev.target.value)}
            onKeyDown={(ev) => {
              // Enter picks the first match rather than sending the whole form.
              if (ev.key === "Enter") { ev.preventDefault(); if (results?.[0]) pick(results[0]); }
            }} />
          <div className="place-results" id={`${id}-results`} aria-live="polite">
            {state === "searching" && !results && <p className="muted small under-way"><LogoMark working late size={18} />{t("Searching…")}</p>}
            {state === "failed" && <p className="error small">{t("The search didn't answer. Try again in a moment.")}</p>}
            {results && results.length > 0 && (
              <ul role="listbox">
                {results.map((r, i) => (
                  <li key={`${r.source}${r.source_id}${i}`} role="option" aria-selected="false">
                    <button type="button" onClick={() => pick(r)}>
                      <strong>{r.name}</strong>
                      {r.detail && <span className="muted">{r.detail}</span>}
                      {r.mine && <span className="tag">{t("saved")}</span>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {state === "down" && <p className="error small">{results?.length ? t("The place search isn't answering right now, so only places you've used before are shown. Try again in a minute.") : t("The place search isn't answering right now. That doesn't mean the place isn't there: try again in a minute.")}</p>}
            {state === "out" && <p className="error small">{results?.length ? t("The place search hasn't been answering for a while and may take longer to come back. Only places you've used before are shown.") : t("The place search hasn't been answering for a while and may take longer to come back. That doesn't mean the place isn't there.")}</p>}
            {credit && results && results.some((r) => !r.place_id) && (
              <p className="muted small place-credit"><a href={credit.url} target="_blank" rel="noreferrer">{credit.text}</a>{" · "}<a href={credit.data_url} target="_blank" rel="noreferrer">{credit.data}</a></p>
            )}
            {results && results.length === 0 && state === "idle" && (
              <p className="muted small"><T text="No matches for “{trim}”. Try a city name." trim={query.trim()} /></p>
            )}
          </div>
        </>
      )}
      {PLACE_KEYS.map((k) => <input key={k} type="hidden" name={name(k)} value={values[k]} readOnly />)}
    </div>
  );
}

export interface GroupLevel { name: string; label: string; value: string }

/** A level per group of followers for one stay, event or trip. */
export function GroupLevels({ groups, levels, trip, peopleOnly }: { groups: GroupLevel[]; levels: [string, string][]; trip?: boolean; peopleOnly?: boolean }) {
  if (!groups.length) return null;
  return (
    <fieldset className="group-levels">
      <legend><T text="Who sees this <span>(optional)</span>" span={<span className="muted small" />} /></legend>
      <p className="muted small">
        {trip ? t("By default each follower sees the trip's stays at the level you gave them.") : t("By default each follower sees this at the level you gave them, if it's marked for followers.")}{" "}<T text="Set a level for a group to change that for its members, up or down. <a>Groups</a>" a={<a href="/sharing/" />} />
        {peopleOnly && <>{" "}<strong>{t("Here it counts only for members who are on it.")}</strong></>}
      </p>
      <div className="form-grid">
        {groups.map((g) => (
          <div className="field" key={g.name}>
            <label htmlFor={`id_${g.name}`}>{g.label}</label>
            <select name={g.name} id={`id_${g.name}`} defaultValue={g.value}>
              <option value="">{t("Their own level")}</option>
              {levels.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </div>
        ))}
      </div>
    </fieldset>
  );
}
