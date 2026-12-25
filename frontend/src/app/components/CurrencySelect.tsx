import { useShared } from "@/lib/router";
import { CURRENCIES } from "@/lib/currencies";
import { locale, t } from "../../i18n";

let names: Intl.DisplayNames | null | undefined;
let namesFor = "";

/** "EUR · Euro" in the reader's language; only the code where the browser has no name for it. */
export function currencyLabel(code: string): string {
  if (names === undefined || namesFor !== locale()) {
    namesFor = locale();
    try { names = new Intl.DisplayNames(namesFor, { type: "currency" }); } catch { names = null; }
  }
  let name: string | undefined;
  try { name = names?.of(code); } catch { /* not a code the browser knows */ }
  return name && name !== code ? `${code} · ${name}` : code;
}

type Props = Omit<React.SelectHTMLAttributes<HTMLSelectElement>, "children"> & {
  /** The codes to offer; every currency the server accepts when left out. */
  codes?: string[];
  /** Offer an empty choice first, for a field that may stay empty. */
  optional?: boolean;
};

/** One way to choose a currency everywhere: a list, never typed. The person's own currencies come
    first, then all of them by code, each with its name. A saved code is always offered, known or not. */
export function CurrencySelect({ codes = CURRENCIES, optional, ...select }: Props) {
  const mine = (useShared().user?.currencies ?? []).filter((c) => codes.includes(c));
  const now = String(select.value ?? select.defaultValue ?? "");
  const odd = now && !codes.includes(now) ? [now] : [];
  const option = (c: string) => <option key={c} value={c}>{currencyLabel(c)}</option>;
  return (
    <select {...select}>
      {(optional || !now) && <option value="">{optional ? t("None") : t("Choose")}</option>}
      {odd.map(option)}
      {mine.length > 0 && <optgroup label={t("Yours")}>{mine.map(option)}</optgroup>}
      <optgroup label={t("All currencies")}>{codes.filter((c) => !mine.includes(c)).map(option)}</optgroup>
    </select>
  );
}
