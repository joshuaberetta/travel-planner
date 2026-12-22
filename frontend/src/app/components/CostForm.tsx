/* The form for a shared cost on a group trip: what, how much, who paid, and
   how it is split (equally, by shares, by percentage or by amount). The
   server does the real sums; what each person pays is previewed here. */
import { useMemo, useState } from "react";
import { FormErrors } from "@/components/Form";
import { Form } from "@/lib/router";

export interface CostFormData {
  values: {
    description: string; amount: string; currency: string; date: string; category: string;
    paid_by: number | null; split: string; parts: Record<string, string>; notes: string;
  };
  people: { id: number; name: string; you: boolean }[];
  splits: [string, string][];
  categories: [string, string][];
  max_receipts: number;
}

const num = (text: string) => { const n = Number(String(text).replace(",", ".")); return Number.isFinite(n) ? n : 0; };
const money = (n: number) => n.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function CostForm({ form, action, errors, submit, receiptsLeft, extra }: {
  form: CostFormData; action: string; errors: string[]; submit: string; receiptsLeft: number; extra?: Record<string, string>;
}) {
  const v = form.values;
  const [amount, setAmount] = useState(v.amount);
  const [currency, setCurrency] = useState(v.currency);
  const [mode, setMode] = useState(v.split || "equal");
  const [inn, setInn] = useState<Record<number, boolean>>(() => Object.fromEntries(form.people.map((p) => [p.id, String(p.id) in v.parts])));
  const [parts, setParts] = useState<Record<number, string>>(() => Object.fromEntries(form.people.map((p) => [p.id, v.parts[String(p.id)] ?? ""])));
  const [files, setFiles] = useState(0);

  const total = num(amount);
  const chosen = form.people.filter((p) => inn[p.id]);
  const preview = useMemo(() => {
    const out: Record<number, number> = {};
    if (mode === "equal") for (const p of chosen) out[p.id] = total / (chosen.length || 1);
    else if (mode === "amount") for (const p of chosen) out[p.id] = num(parts[p.id]);
    else {
      const sum = chosen.reduce((s, p) => s + num(parts[p.id]), 0);
      for (const p of chosen) out[p.id] = sum ? (total * num(parts[p.id])) / sum : 0;
    }
    return out;
  }, [mode, chosen, parts, total]);
  const given = chosen.reduce((s, p) => s + num(parts[p.id]), 0);
  let hint = "";
  let off = false;
  if (!chosen.length) { hint = "Choose at least one person."; off = true; }
  else if (mode === "percent") { off = Math.abs(given - 100) > 0.005; hint = off ? `${+given.toFixed(2)}% so far: ${given < 100 ? `${+(100 - given).toFixed(2)}% left` : `${+(given - 100).toFixed(2)}% too much`}` : "Adds up to 100%"; }
  else if (mode === "amount") { off = Math.abs(given - total) > 0.005; hint = off ? `${money(given)} of ${money(total)}: ${given < total ? `${money(total - given)} left` : `${money(given - total)} too much`}` : "Adds up"; }
  else if (mode === "shares") { off = given <= 0; hint = off ? "Give each person a number of shares, such as 2 and 1." : `${+given.toFixed(2)} shares in all`; }
  else hint = total ? `${money(total / chosen.length)} ${currency} each` : "";
  const unit = mode === "percent" ? "%" : mode === "amount" ? currency : mode === "shares" ? "shares" : "";

  return (
    <Form action={action} className="form cost-form" encType="multipart/form-data">
      {Object.entries(extra ?? {}).map(([k, val]) => <input key={k} type="hidden" name={k} value={val} />)}
      {errors.length > 0 && <FormErrors form={{ errors }} />}
      <p className="cost-what">
        <label htmlFor="cost-description">What was it for?</label>
        <input id="cost-description" name="description" defaultValue={v.description} maxLength={200} required />
      </p>
      <div className="cost-grid">
        <p><label htmlFor="cost-amount">Amount</label>
          <input id="cost-amount" name="amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required /></p>
        <p><label htmlFor="cost-currency">Currency</label>
          <input id="cost-currency" name="currency" value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} maxLength={3} size={4} autoCapitalize="characters" required /></p>
        <p><label htmlFor="cost-date">Date</label>
          <input id="cost-date" name="date" type="date" defaultValue={v.date} required /></p>
        <p><label htmlFor="cost-paid">Paid by</label>
          <select id="cost-paid" name="paid_by" defaultValue={v.paid_by ?? ""} required>
            {v.paid_by === null && <option value="">Choose</option>}
            {form.people.map((p) => <option key={p.id} value={p.id}>{p.you ? `${p.name} (you)` : p.name}</option>)}
          </select></p>
        <p><label htmlFor="cost-category">Category</label>
          <select id="cost-category" name="category" defaultValue={v.category}>
            {form.categories.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></p>
      </div>

      <fieldset className="cost-split">
        <legend>Split</legend>
        <div className="seg" role="group" aria-label="How to split it">
          {form.splits.map(([value, label]) => (
            <button key={value} type="button" aria-pressed={mode === value} onClick={() => setMode(value)}>{label}</button>
          ))}
        </div>
        <input type="hidden" name="split" value={mode} />
        <ul className="cost-people">
          {form.people.map((p) => (
            <li key={p.id} className={inn[p.id] ? "" : "out"}>
              <label className="cost-who">
                <input type="checkbox" name={`in_${p.id}`} checked={!!inn[p.id]} onChange={(e) => setInn({ ...inn, [p.id]: e.target.checked })} />
                <span>{p.name}{p.you && <span className="muted"> (you)</span>}</span>
              </label>
              {mode !== "equal" && inn[p.id] && (
                <span className="cost-part">
                  <input name={`part_${p.id}`} inputMode="decimal" value={parts[p.id]} aria-label={`${p.name}: ${unit}`}
                    onChange={(e) => setParts({ ...parts, [p.id]: e.target.value })} />
                  <span className="muted small">{unit}</span>
                </span>
              )}
              <span className="cost-pays small muted">{inn[p.id] && total > 0 && mode !== "amount" ? `${money(preview[p.id] ?? 0)} ${currency}` : ""}</span>
            </li>
          ))}
        </ul>
        <p className={`cost-hint small ${off ? "error" : "muted"}`} role="status">{hint}</p>
      </fieldset>

      <p><label htmlFor="cost-notes">Notes <span className="muted">(optional)</span></label>
        <textarea id="cost-notes" name="notes" rows={2} defaultValue={v.notes} maxLength={2000} /></p>

      {receiptsLeft > 0 && (
        <p>
          <label htmlFor="cost-receipts">Receipts <span className="muted">(optional, up to {receiptsLeft} {receiptsLeft === 1 ? "picture" : "pictures"})</span></label>
          <input id="cost-receipts" name="receipts" type="file" accept="image/jpeg,image/png,image/webp" multiple={receiptsLeft > 1}
            onChange={(e) => setFiles(e.target.files?.length ?? 0)} />
          {files > receiptsLeft && <span className="error small" role="alert">Only the first {receiptsLeft} will be kept.</span>}
        </p>
      )}
      <div className="form-actions"><button type="submit" className="button">{submit}</button></div>
    </Form>
  );
}
