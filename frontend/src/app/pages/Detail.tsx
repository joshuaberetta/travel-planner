/* One item to read: a booking, an event, a cost, a step, a person. Changing it is the Edit button. */
import type { ReactNode } from "react";
import { Back, Dot, Out, Prose, here } from "@/components/bits";
import { Copy } from "@/components/CopyField";
import { type StayCheck, StayChecks } from "@/components/StayChecks";
import { BlockButton, More } from "@/components/BlockButton";
import { type ReceiptFile, Receipts } from "@/components/Receipt";
import { PostButton } from "@/lib/router";
import { t } from "../../i18n";

interface Item { label: string; url: string; note?: string }
interface Base { label: string }
type Fact = Base & (
  | { kind: "text" | "big" | "copy" | "phone" | "email" | "out" | "prose"; value: string; late?: boolean }
  | { kind: "map"; value: string; url: string }
  | { kind: "lines"; value: string[] }
  | { kind: "links" | "sources"; value: Item[] }
  | { kind: "receipts" | "documents"; value: ReceiptFile[] }
);
type Sent = Record<string, string | number>;
interface Action { label: string; url?: string; post?: string; next?: string; data?: Sent }
interface Props {
  title: string; kicker: string; icon: string; lede: string; pills: string[]; facts: Fact[]; back: Item; edit: string | null;
  delete: { url: string; ask: string; next: string; data?: Sent } | null; confirm_delete?: string | null; actions: Action[]; only_you: boolean;
  block?: { url: string; name: string; together: boolean } | null;
  wallet?: { apple?: string; google?: string }; stay_checks?: StayCheck[]; colour?: string; empty?: string;
}

function List({ children }: { children: ReactNode[] }) {
  return children.length === 1 ? <>{children}</> : <ul className="plain">{children.map((c, i) => <li key={i}>{c}</li>)}</ul>;
}

function Value({ f }: { f: Fact }) {
  switch (f.kind) {
    case "big": return <strong className="detail-big">{f.value}</strong>;
    case "copy": return <span className="detail-copy"><code className="ref">{f.value}</code> <Copy value={f.value} label={t("Copy {what}", { what: f.label })} /></span>;
    case "phone": return <a href={`tel:${f.value.replace(/[^+\d]/g, "")}`} dir="ltr">{f.value}</a>;
    case "email": return <a href={`mailto:${f.value}`} dir="ltr">{f.value}</a>;
    case "out": return <Out href={f.value}>{f.value.replace(/^https?:\/\/(www\.)?/i, "").replace(/\/$/, "")}</Out>;
    case "map": return <Out href={f.url}><span dir="auto">{f.value}</span></Out>;
    case "prose": return <Prose text={f.value} />;
    case "lines": return <List>{f.value.map((v, i) => <span key={i} dir="auto">{v}</span>)}</List>;
    case "sources": return <List>{f.value.map((v, i) => <Out key={i} href={v.url}>{v.label}</Out>)}</List>;
    case "receipts": case "documents": return null;  // pictures, under the facts
    case "links": return <List>{f.value.map((v, i) => <span key={i}><a href={v.url}>{v.label}</a>{v.note && <span className="muted small"> {v.note}</span>}</span>)}</List>;
    default: return <span className={f.late ? "hot" : undefined} dir="auto">{f.value}</span>;
  }
}

/** Apple Wallet isn't on Android, and a card for Google Wallet can't be added on an iPhone. */
function Wallet({ apple, google }: { apple?: string; google?: string }) {
  const phone = navigator.userAgent;
  const links = [
    apple && !/Android/i.test(phone) && { url: apple, label: t("Add to Apple Wallet") },
    google && !/iPhone|iPad/i.test(phone) && { url: google, label: t("Add to Google Wallet") },
  ].filter((x) => !!x);
  if (!links.length) return null;
  return (
    <div className="detail-wallet">
      <div className="actions">{links.map((l) => <a key={l.url} className="button secondary" href={l.url} data-native>{l.label}</a>)}</div>
      <p className="muted small">{t("A card with your plan, for the lock screen. It doesn't replace the boarding pass or ticket. After a change, add it again.")}</p>
    </div>
  );
}

export default function Detail(p: Props) {
  const facts = p.facts.filter((f) => f.kind !== "receipts" && f.kind !== "documents");
  const receipts = p.facts.flatMap((f) => (f.kind === "receipts" ? f.value : []));
  const papers = p.facts.flatMap((f) => (f.kind === "documents" ? f.value.map((v) => ({ ...v, document: true })) : []));
  return (
    <div className="narrow detail">
      <Back href={p.back.url}>{p.back.label}</Back>
      <p className="detail-kicker muted">{p.icon && <span aria-hidden="true">{p.icon} </span>}{p.kicker}{p.pills.map((x) => <span key={x} className="pill">{x}</span>)}</p>
      <h1>{p.colour && <Dot colour={p.colour} />}<bdi>{p.title}</bdi></h1>
      {p.lede && <p className="lede">{p.lede}</p>}
      {(p.edit || p.actions.length > 0) && (
        <div className="actions detail-actions">
          {p.edit && <a className="button" href={p.edit}>{t("Edit")}</a>}
          {p.actions.map((a) => a.post
            ? <PostButton key={a.label} to={a.post} data={{ ...a.data, next: a.next ?? here() }} className="button secondary">{a.label}</PostButton>
            : <a key={a.label} className="button secondary" href={a.url}>{a.label}</a>)}
        </div>
      )}
      {facts.length > 0
        ? <dl className="facts">{facts.map((f, i) => <div key={i}><dt>{f.label}</dt><dd><Value f={f} /></dd></div>)}</dl>
        : p.empty && <p className="empty">{p.empty}</p>}
      {receipts.length > 0 && <Receipts list={receipts} of={p.title} />}
      {papers.length > 0 && <Receipts list={papers} of={p.title} heading={t("Tickets and documents")} />}
      {p.stay_checks && p.stay_checks.length > 0 && (
        <section className="card detail-checks">
          <h2>{t("What you wanted checked")}</h2>
          <StayChecks checks={p.stay_checks} />
        </section>
      )}
      {p.wallet && <Wallet {...p.wallet} />}
      <div className="detail-foot small">
        <Copy value={() => location.origin + location.pathname} label={t("Copy link")} text={t("Copy link")} />
        <span className="muted">{p.only_you ? t("The link opens for you alone.") : t("The link opens only for people who can already see this.")}</span>
        {p.block && <More label={t("More about {name}", { name: p.block.name })}><BlockButton to={p.block.url} name={p.block.name} together={p.block.together ? "trips" : ""} /></More>}
        {p.delete && <PostButton to={p.delete.url} data={{ ...p.delete.data, next: p.delete.next }} confirm={p.delete.ask} danger className="link danger">{t("Delete")}</PostButton>}
        {p.confirm_delete && <a className="danger" href={p.confirm_delete}>{t("Delete")}</a>}
      </div>
    </div>
  );
}
