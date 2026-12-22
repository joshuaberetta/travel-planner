/* Small pieces used on many pages. */
import type { ReactNode } from "react";
import { PostButton } from "../lib/router";
import { Icon } from "./Icon";

export interface PersonRef { id: number; name: string; colour: string }
export interface LinkRef { label: string; url: string }
export interface Source { title: string; url: string }

export const here = () => location.pathname + location.search;
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function Dot({ colour }: { colour: string }) {
  return <span className="dot" style={{ background: colour }} />;
}

export function Who({ person }: { person: PersonRef }) {
  return <><Dot colour={person.colour} />{person.name}</>;
}

/** A link to another site: opens beside the app and tells the site nothing about where it came from. */
export function Out({ href, children }: { href: string; children: ReactNode }) {
  const safe = /^https?:\/\//i.test(href) ? href : undefined;  // never javascript: or data:
  return safe ? <a href={safe} target="_blank" rel="noopener noreferrer">{children}</a> : <>{children}</>;
}

/** Text someone typed, keeping its line breaks. With `links`, web addresses in it become links. */
export function Prose({ text, links, className = "prose" }: { text: string; links?: boolean; className?: string }) {
  if (!text) return null;
  return <div className={className} style={{ whiteSpace: "pre-line" }}>{links ? <Linked text={text} /> : text}</div>;
}

export function Linked({ text }: { text: string }) {
  const parts = text.split(/(https?:\/\/[^\s<>"']+[^\s<>"'.,;:!?)])/g);
  return <>{parts.map((part, i) => (i % 2 ? <Out key={i} href={part}>{part}</Out> : part))}</>;
}

export function Sources({ list }: { list: Source[] }) {
  return <>{list.map((s, i) => <span key={i}>{i > 0 && " · "}<Out href={s.url}>{s.title || s.url}</Out></span>)}</>;
}

export function PageHead({ title, children, level = 1 }: { title: ReactNode; children?: ReactNode; level?: 1 | 2 }) {
  const H = level === 1 ? "h1" : "h2";
  return (
    <div className="page-head">
      <H>{title}</H>
      {children && <div className="actions">{children}</div>}
    </div>
  );
}

export function Back({ href, children }: { href: string; children: ReactNode }) {
  return <p className="back"><a href={href}>← {children}</a></p>;
}

/** "Delete" as a link-styled button that asks first and comes back to this page. */
export function DeleteButton({ to, ask, label = "Delete", next }: { to: string; ask: string; label?: string; next?: string }) {
  return <PostButton to={to} data={{ next: next ?? here() }} confirm={ask} className="link danger">{label}</PostButton>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

/** A locked feature: what it is, and where to get it. */
export function Locked({ children, plan = "Plus" }: { children: ReactNode; plan?: string }) {
  return (
    <div className="card locked">
      <Icon name="shield" />
      <div>{children} <a href="/pricing/">See {plan}</a></div>
    </div>
  );
}
