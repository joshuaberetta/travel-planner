/* Ticking people in a form. A few are boxes as before; with more, only those
   ticked show, and a search brings up the others: a form is never a wall of
   everyone you know. The boxes are ordinary ones, so the form posts the same. */
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { finds } from "./plansview";
import { t, tn } from "../../i18n";

/** Up to this many, everyone has a box in sight. */
export const FEW = 8;

export function PeopleField({ legend, name, choices, value = [], required, className = "field checks", children }: {
  legend: ReactNode; name: string; choices: [string, string][]; value?: string[]; required?: boolean; className?: string; children?: ReactNode;
}) {
  const [ticked, setTicked] = useState(() => new Set(value));
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLFieldSetElement>(null);
  const id = useId();
  const many = choices.length > FEW;
  // Whoever is on it already comes first, in the order there was when the page opened.
  const [order] = useState(() => [...choices.filter(([v]) => ticked.has(v)), ...choices.filter(([v]) => !ticked.has(v))]);

  useEffect(() => {
    if (!open) return;
    const outside = (ev: Event) => { if (!root.current?.contains(ev.target as Node)) { setOpen(false); setQ(""); } };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("focusin", outside); };
  }, [open]);

  const flip = (v: string, on: boolean) => setTicked((old) => { const next = new Set(old); if (on) next.add(v); else next.delete(v); return next; });
  const there = new Map(choices);
  const seen = (v: string, label: string) => !many || ticked.has(v) || (open && finds(q, label));
  const matches = order.filter(([v, label]) => there.has(v) && !ticked.has(v) && finds(q, label)).length;
  return (
    <fieldset className={className} ref={root}>
      <legend>{legend}{required && " *"}</legend>
      {many && (
        <input type="search" className="pick-search" value={q} autoComplete="off" aria-label={t("Search people by name")} aria-controls={id}
          placeholder={tn("Search {n} person…", "Search {n} people…", choices.length)}
          onFocus={() => setOpen(true)} onChange={(ev) => { ev.stopPropagation(); setQ(ev.target.value); setOpen(true); }}
          onKeyDown={(ev) => {
            if (ev.key === "Escape" && open) { ev.stopPropagation(); setOpen(false); setQ(""); }
            // Enter ticks the only one left rather than sending the whole form.
            if (ev.key !== "Enter") return;
            ev.preventDefault();
            if (matches === 1) { root.current?.querySelector<HTMLInputElement>("label:not([hidden]) input:not(:checked)")?.click(); setQ(""); }
          }} />
      )}
      <div id={id} className={many && open ? "pick-open" : undefined}>
        {order.filter(([v]) => there.has(v)).map(([v, label]) => (
          <label key={v} className="check" hidden={!seen(v, label)}>
            <input type="checkbox" name={name} value={v} checked={ticked.has(v)} onChange={(ev) => flip(v, ev.target.checked)} /> {there.get(v)}
          </label>
        ))}
        {many && open && matches === 0 && <span className="muted small">{t("Nobody by that name.")}</span>}
      </div>
      {children}
    </fieldset>
  );
}
