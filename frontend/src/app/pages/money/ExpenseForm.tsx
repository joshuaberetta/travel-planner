import { PdfLink, Receipt, type ReceiptFile, receiptAlt } from "@/components/Receipt";
import { WithFile } from "@/components/ChatFiles";
import { AlreadyEntered, Field, Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { readAmount } from "@/components/CostForm";
import { FormActions } from "@/components/Money";
import { Form, PostButton } from "@/lib/router";
import { useEffect, useRef, useState } from "react";
import { t, tn } from "../../../i18n";

interface Receipts { upload: string; max: number; is_work: boolean; list: (ReceiptFile & { id: number; name: string })[] }
interface Kind { back?: boolean; split?: boolean; now: "personal" | "work"; url: string; pots: { code: string; title: string }[]; budget?: string }
interface Props { with_file?: Parameters<typeof WithFile>[0]["file"]; me?: string; treat_url?: string; given_part?: string; heading: string; form: DjangoForm; cancel: string; delete_url: string | null; receipts?: Receipts | null; kind?: Kind | null; work_for_names?: string[]; own_categories?: string[]; duplicate?: string[]; budgets_without_back?: string[] }

/** "me: 2, 14: 1" as a map: the form's own boxes send parts by id. */
function readParts(text: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  for (const bit of String(text ?? "").split(",")) {
    const at = bit.lastIndexOf(":");
    if (at > 0 && bit.slice(at + 1).trim()) out[bit.slice(0, at).trim()] = bit.slice(at + 1).trim();
  }
  return out;
}

/** Kept in one fold, which opens by itself when one of these is filled or refused. */
const MORE = [
  "own_category", "planned", "given", "given_amount", "given_table", "given_treated", "is_work", "work_for", "work_part", "claim",
  "back_from", "back_part", "back_got", "back_date", "covers_from", "covers_to", "split_with", "split_ways", "split_parts", "settled_with", "lost_with",
  "split_unnamed_back", "split_unnamed_lost", "notes", "purpose", "work_event", "attendees", "charged", "charged_currency", "rate",
];
/** What the expense belongs to: in the fold, or on the form itself once it says something. */
const LINKS = ["trip", "stay", "booking", "bucket"];
const says = (v: unknown) => (Array.isArray(v) ? v.length > 0 : v !== false && !["", "0", "{}", "null", "undefined"].includes(String(v)));

export default function ExpenseForm({ me, heading, form, cancel, delete_url, receipts, kind, work_for_names, own_categories, duplicate, budgets_without_back, treat_url, given_part, with_file }: Props) {
  const f = form.fields;
  const some = (name: string, min: number) => (f[name]?.choices?.length ?? 0) >= min;
  const claimFilled = ["purpose", "work_event", "attendees", "charged", "rate"].some((n) => f[n]?.value || f[n]?.errors?.length);
  const left = receipts ? receipts.max - receipts.list.length : 0;
  const picked = (name: string) => { const v = f[name]?.value; return Array.isArray(v) ? v.length > 0 : false; };
  const unnamedSaid = ["split_unnamed_back", "split_unnamed_lost"].some((n) => Number(f[n]?.value) > 0 || f[n]?.errors?.length);
  const split = picked("split_with") || Number(f.split_ways?.value) > 0 || unnamedSaid
    || ["split_ways", "split_mode", "split_parts"].some((n) => f[n]?.errors?.length);
  // "Work for" shows once Work is ticked, and ticking it starts on reimbursable, as elsewhere.
  const [work, setWork] = useState(Boolean(f.is_work?.value));
  // What comes back shows once the cost is said to be paid back.
  const [back, setBack] = useState(String(f.claim?.value ?? ""));
  // In a named budget that leaves paid-back costs out, a cost said to be paid back stops counting there.
  const [bucket, setBucket] = useState(String(f.bucket?.value ?? ""));
  const kept = Boolean(bucket) && (budgets_without_back ?? []).includes(bucket);
  // An uneven split: one number box for you and one for each person ticked.
  const [withIds, setWithIds] = useState<string[]>(Array.isArray(f.split_with?.value) ? f.split_with.value.map(String) : []);
  const [mode, setMode] = useState(String(f.split_mode?.value || "equal"));
  const [parts, setParts] = useState<Record<string, string>>(() => readParts(f.split_parts?.value));
  const sharers: [string, string][] = [["me", t("You")], ...(f.split_with?.choices ?? []).map(([v, l]) => [String(v), String(l)] as [string, string]).filter(([v]) => withIds.includes(v))];
  const partsText = sharers.filter(([k]) => (parts[k] ?? "").trim()).map(([k]) => `${k}: ${mode === "amount" && readAmount(parts[k]) > 0 ? readAmount(parts[k]) : parts[k].trim()}`).join("; ");
  // For others: a treat can be the parts of those treated at the table.
  const [givenKind, setGivenKind] = useState(String(f.given?.value ?? ""));
  // A refused save: name what to check, open its section and go there (on a phone the page is long).
  const names: Record<string, string> = { description: t("What was it"), actual: t("Amount") };
  const wrong = Object.values(f).filter((x) => x?.errors?.length).map((x) => `“${names[x.name] ?? x.label}”`);
  const card = useRef<HTMLDivElement>(null);
  const linked = LINKS.filter((n) => says(f[n]?.value));
  const more = MORE.some((n) => says(f[n]?.value) || f[n]?.errors?.length)
    || ["paid_by", "split_mode", ...LINKS].some((n) => f[n]?.errors?.length)
    || (says(f.paid_by?.value) && String(f.paid_by?.value) !== me) || !["", "equal"].includes(String(f.split_mode?.value ?? ""));
  useEffect(() => {
    const first = card.current?.querySelector<HTMLElement>('[aria-invalid="true"], small.error');
    if (!first) return;
    for (let el = first.parentElement; el; el = el.parentElement) if (el instanceof HTMLDetailsElement) el.open = true;
    // After the router has put the new page at its top.
    const later = window.setTimeout(() => first.scrollIntoView({ block: "center" }), 80);
    return () => window.clearTimeout(later);
  }, [form]);
  const onWork = (e: React.FormEvent<HTMLFormElement>) => {
    const box = e.target as HTMLInputElement;
    if (box.name === "given") setGivenKind(box.value);
    if (box.name === "split_mode") setMode(box.value);
    if (box.name === "split_with") setWithIds((old) => (box.checked ? [...old, box.value] : old.filter((v) => v !== box.value)));
    if (box.name === "claim") setBack(box.value);
    if (box.name === "bucket") setBucket(box.value);
    if (box.name !== "is_work") return;
    setWork(box.checked);
    const claim = e.currentTarget.querySelector<HTMLSelectElement>('select[name="claim"]');
    // Ticking Work starts on "to be paid back", except in such a budget: there it stays counted.
    if (claim && box.checked && !claim.value && !kept) claim.value = "reimbursable";
    if (claim && !box.checked) claim.value = "";
    if (claim) setBack(claim.value);
  };
  // A box the browser refuses can't be pointed at inside a closed fold.
  const unfold = (e: React.InvalidEvent<HTMLElement>) => {
    for (let el = e.target as HTMLElement | null; el; el = el.parentElement) if (el instanceof HTMLDetailsElement) el.open = true;
  };
  return (
    <div className="narrow" ref={card} onInvalidCapture={unfold}>
      <h1>{heading}</h1>
      <Form className="card form" onChange={onWork}>
        <FormErrors form={form} />
        <AlreadyEntered items={duplicate} />
        <WithFile file={with_file} />
        <HiddenFields form={form} />
        <Field field={f.description} label={names.description} />
        {wrong.length > 0 && <p className="error small" role="alert">{t("Not saved. Check: {fields}.", { fields: wrong.join(", ") })}</p>}
        <div className="form-grid">
          <Field field={f.actual} label={names.actual} />
          <Fields form={form} names={["currency", "date", "category"]} grid={false} />
        </div>
        <Fields form={form} names={linked} />
        <details className="fold expense-more" open={more || undefined}>
          <summary>{t("More: work, split, trip, for others")}</summary>
          <Fields form={form} names={["own_category", "planned"]} />
          <h2>{t("Work, or paid back")}</h2>
          <Fields form={form} names={[
            "is_work", ...(work ? ["work_for", "work_part"] : []), "claim",
            ...(back ? [...(work ? [] : ["back_from", "back_part"]), "back_got", "back_date"] : []),
          ]} />
          {kept && back && <p className="muted small" role="status">{t("Paid back, it won't count in this budget.")}</p>}
          {(work || back || claimFilled) && (
            <>
              <h3>{t("Details for a work claim")}</h3>
              <p className="muted small">{t("All optional. Vagemo only keeps them for you: it doesn't make or send the claim.")}</p>
              <Field field={f.purpose} />
              <Field field={f.work_event} />
              <Field field={f.attendees} />
              <Fields form={form} names={["charged", "charged_currency", "rate"]} />
            </>
          )}
          <h2>{t("Split it with others")}</h2>
          <Field field={f.paid_by} />
          {some("split_with", 1) && <Field field={f.split_with} />}
          <Field field={f.split_ways} />
          {(withIds.length > 0 || split) && some("split_with", 1) && <Field field={f.split_mode} />}
          {some("split_with", 1) && mode !== "equal" && withIds.length > 0 && (
            <fieldset className="split-parts">
              <legend>{f.split_parts?.label}</legend>
              <input type="hidden" name={f.split_parts?.html_name ?? "split_parts"} value={partsText} />
              {sharers.map(([key, name]) => (
                <p key={key}><label htmlFor={`part-${key}`}>{name}</label>
                  <input id={`part-${key}`} inputMode="decimal" autoComplete="off" value={parts[key] ?? ""} onChange={(e) => setParts({ ...parts, [key]: e.target.value })} /></p>
              ))}
              <p className="muted small">{t("Shares, percentages or amounts, as chosen above.")}</p>
              {(f.split_parts?.errors ?? []).map((text) => <p key={text} className="error small">{text}</p>)}
            </fieldset>
          )}
          {(withIds.length > 0 || split || picked("settled_with") || picked("lost_with")) && some("split_with", 1) && <Fields form={form} names={["settled_with", "lost_with"]} />}
          {(Number(f.split_ways?.value) > 0 || unnamedSaid) && <Fields form={form} names={["split_unnamed_back", "split_unnamed_lost"]} />}
          <h2>{t("Trip and budget")}</h2>
          <Fields form={form} names={LINKS.filter((n) => !linked.includes(n) && (n === "stay" || n === "bucket" || some(n, 2)))} />
          <div className="given-fields">
            <Field field={f.given} />
            {givenKind === "treat" && (
              <>
                <Fields form={form} names={["given_table", "given_treated"]} />
                <p className="muted small">{t("Left empty, all of it counts as the treat, your own meal too. If the cost changes, the treat is worked out again.")}</p>
              </>
            )}
            {givenKind && given_part && <p className="small" role="status">{t("As saved, {amount} counts as for others.", { amount: given_part })}</p>}
            {givenKind && <Field field={f.given_amount} />}
            {givenKind && <p className="muted small">{t("A typed amount stays as typed if the cost changes.")}</p>}
            {givenKind && back && <p className="muted small">{t("While it is to be paid back, it doesn't count as for others.")}</p>}
            {treat_url && !givenKind && (
              <p className="small">{t("Someone's part won't be paid back.")} <button type="button" className="link" onClick={(e) => {
                // Set here and saved with the rest, so nothing typed is lost.
                const select = e.currentTarget.form?.elements.namedItem("given");
                if (select instanceof HTMLSelectElement) select.value = "treat";
                setGivenKind("treat");
              }}>{t("Count it as a treat")}</button></p>
            )}
          </div>
          <h2>{t("Paid ahead, or for a stretch of time")}</h2>
          <Fields form={form} names={["covers_from", "covers_to"]} />
          <Field field={f.notes} />
        </details>
        <datalist id="own-categories">{(own_categories ?? []).map((n) => <option key={n} value={n} />)}</datalist>
        <datalist id="work-for-names">{(work_for_names ?? []).map((n) => <option key={n} value={n} />)}</datalist>
        <FormActions cancel={cancel} deleteUrl={delete_url} />
      </Form>
      {receipts && (
        <section className="card form" aria-labelledby="receipts">
          <h2 id="receipts">{t("Receipts")}</h2>
          {receipts.list.length === 0
            ? <p className={receipts.is_work ? "small error" : "muted small"}>{receipts.is_work ? t("No receipt yet. A claim usually needs one.") : t("No receipt attached.")}</p>
            : (
              <ul className="receipt-files">
                {receipts.list.map((r, i) => (
                  <li key={r.id}>
                    {r.pdf ? <PdfLink file={r} /> : <span className="receipt-side"><Receipt file={r} alt={receiptAlt(i + 1, String(f.description?.value ?? "") || t("this expense"))} look="side" /><span dir="auto">{r.name}</span></span>}
                    <PostButton className="link" to={receipts.upload} data={{ remove: r.id }} danger confirm={t("Remove “{name}”?", { name: r.name })}>{t("Remove")}</PostButton>
                  </li>
                ))}
              </ul>
            )}
          {left > 0 ? (
            <Form action={receipts.upload} encType="multipart/form-data" native>
              <p className="muted small">{t("Photos or PDFs, up to 10 MB each. Only you can open them, and an assistant you let see your bookings. A photo is kept without its location.")}</p>
              <input type="file" name="receipts" accept="application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif" multiple={left > 1} required aria-label={t("Receipt files")} />
              <div className="form-actions"><button type="submit" className="button secondary">{t("Attach")}</button></div>
            </Form>
          ) : <p className="muted small">{tn("An expense holds {n} receipt at most.", "An expense holds {n} receipts at most.", receipts.max)}</p>}
        </section>
      )}
      {kind && (
        <section className="card form" aria-labelledby="kind">
          <h2 id="kind">{t("What kind of expense")}</h2>
          <p className="muted small">
            {kind.now === "work"
              ? t("Now: work. Only you see it. If it is paid back, it shows as owed back and not as your spending.")
              : kind.back ? t("Now: yours, to be paid back. What comes back shows as owed to you, not as your spending.")
                : kind.split ? t("Now: yours, split with others. Your own part counts in your spending.")
                  : t("Now: only yours. It counts in your own spending.")}
          </p>
          <div className="kind-moves">
            {kind.now === "work"
              ? <PostButton className="button secondary small" to={kind.url} data={{ kind: "personal" }}>{t("Make it only mine")}</PostButton>
              : <PostButton className="button secondary small" to={kind.url} data={{ kind: "work" }}>{t("Make it a work expense")}</PostButton>}
            {kind.pots.map((pot) => (
              <PostButton key={pot.code} className="button secondary small" to={kind.url} data={{ kind: "shared", pot: pot.code }}
                confirm={kind.budget
                  ? t("Move it into “{pot}”, split equally? Everyone in that pot will see it. It leaves your budget “{budget}”, and your share counts in your personal spending.", { pot: pot.title, budget: kind.budget })
                  : t("Move it into “{pot}”, split equally? Everyone in that pot will see it.", { pot: pot.title })}>
                {t("Share it in {pot}", { pot: pot.title })}
              </PostButton>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
