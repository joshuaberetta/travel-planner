/* An address to copy: a read-only field and a Copy button. */
import { useState } from "react";
import { t } from "../../i18n";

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
      <input type="text" readOnly value={value} className="copy-field" aria-label={label} onFocus={(ev) => ev.target.select()} />
      <button type="button" className="button secondary small" onClick={copy}>{copied ? t("Copied") : t("Copy")}</button>
    </p>
  );
}
