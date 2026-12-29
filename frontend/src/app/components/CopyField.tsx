/* An address to copy: a read-only field and a Copy button. */
import { useState } from "react";
import { t } from "../../i18n";

/** A button that copies, and says so. `label` is what a screen reader hears. */
export function Copy({ value, label, text = t("Copy") }: { value: string | (() => string); label: string; text?: string }) {
  const [said, setSaid] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(typeof value === "string" ? value : value());
      setSaid(t("Copied"));
    } catch {
      setSaid(t("Couldn't copy"));
    }
    setTimeout(() => setSaid(""), 2000);
  };
  return <button type="button" className="button secondary small" onClick={copy} aria-label={said || label}><span aria-live="polite">{said || text}</span></button>;
}

export function CopyField({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* no clipboard: the field is selected on click instead */ }
  };
  return (
    <p className="copy-row">
      <input type="text" readOnly value={value} className="copy-field" aria-label={label} onFocus={(ev) => ev.target.select()} onClick={copy} />
      <button type="button" className="button secondary small" onClick={copy}><span aria-live="polite">{copied ? t("Copied") : t("Copy")}</span></button>
    </p>
  );
}
