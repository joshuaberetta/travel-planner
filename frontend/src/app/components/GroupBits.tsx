/* Shared pieces of the group trip pages (pages/group). */
import { type CSSProperties, type ReactNode, useEffect, useRef, useState } from "react";
import type { DjangoForm } from "./Form";
import { Markdown } from "./Markdown";
import { useRouter } from "../lib/router";
import { t } from "../../i18n";

export interface Member {
  id: number; user: number; name: string; colour: string; handle: string;
  role: "organiser" | "co_organiser" | "member" | "viewer"; role_label: string; you: boolean; part: string; blocked: boolean;
}
export interface Me { member: number; role: Member["role"]; role_label: string; can_post: boolean; can_manage: boolean; muted: boolean }
export interface Author { id: number; name: string; colour: string }

const initials = (name: string) => name.trim().slice(0, 1).toUpperCase() || "?";

/** A person as a coloured disc with their initial. */
export function Avatar({ who, small }: { who: { name: string; colour: string } | null; small?: boolean }) {
  return (
    <span className={`g-avatar${small ? " small" : ""}`} title={who?.name ?? t("Someone who left")}
      style={{ "--c": who?.colour ?? "#b9b09b" } as CSSProperties} aria-hidden="true">
      {who ? initials(who.name) : "·"}
    </span>
  );
}

/** A row of overlapping avatars, with "+3" when there are many. */
export function Avatars({ people, max = 6, small }: { people: { name: string; colour: string }[]; max?: number; small?: boolean }) {
  const shown = people.slice(0, max);
  return (
    <span className="g-avatars" role="img" aria-label={people.map((p) => p.name).join(", ")}>
      {shown.map((p, i) => <Avatar key={i} who={p} small={small} />)}
      {people.length > max && <span className={`g-avatar more${small ? " small" : ""}`}>+{people.length - max}</span>}
    </span>
  );
}

const failed = (form: DjangoForm) => form.errors.length > 0 || Object.values(form.fields).some((f) => f.errors.length > 0);

/** Empties a form after it was sent and accepted, and only then: a refresh
    of the page's data (someone else added something) leaves what you typed. */
export function useFormReset(form: DjangoForm) {
  const { busy } = useRouter();
  const [key, setKey] = useState(0);
  const sent = useRef(false);
  useEffect(() => {
    if (!sent.current || busy) return;
    sent.current = false;
    if (!failed(form)) setKey((k) => k + 1);
  }, [busy, form]);
  return { key, onSubmitCapture: () => { sent.current = true; } };
}

/** Text someone wrote: web addresses become links, and @names of people on the trip stand out. */
export function Said({ text, handles }: { text: string; handles: Set<string> }) {
  const names = (words: string) => words.split(/(@[\w.-]{2,40})/g).map((part, i) =>
    i % 2 && handles.has(part.slice(1).toLowerCase().replace(/[.-]+$/, ""))
      ? <b key={i} className="mention">{part}</b>
      : part);
  return <Markdown text={text} className="g-said" plain={names} />;
}

/** A section's heading inside a tab, with something to do on the right. */
export function Section({ title, count, children, aside }: { title: string; count?: number; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="g-section">
      <div className="g-section-head">
        <h2>{title}{count !== undefined && <small>{count}</small>}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** A form that stays folded away until it's wanted, so lists come first on a phone. */
export function Fold({ label, open, children }: { label: string; open?: boolean; children: ReactNode }) {
  return (
    <details className="g-fold card" open={open || undefined}>
      <summary><span className="g-plus" aria-hidden="true">+</span>{label}</summary>
      {children}
    </details>
  );
}
