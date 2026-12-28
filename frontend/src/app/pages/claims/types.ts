export interface Choice { value: string; label: string }
export interface FileRow { code: string; name: string; size: number; picture: boolean; url: string }
export interface Question { key: string; text: string; source: string; answer: string }
export interface Item {
  id: number; kind: string; label: string; hint: string; own: boolean;
  state: "missing" | "incomplete" | "complete" | "skipped";
  problems: string[]; dated: boolean; date: string; questions: Question[]; files: FileRow[]; prompts: string[]; outdated?: boolean;
}
export interface Payment { id: number; amount: string; shown?: string; currency: string; paid_on: string; expense: string; items: Item[] }
export interface Visit {
  id: number; kind: string; kind_label: string; provider: string; date: string; iso: string;
  tests: boolean; outside: boolean; items: Item[]; payments: Payment[];
}
export interface PolicyProps {
  insurer: string; plan: string; number: string; contact: string; renews_days: number | ""; notes: string;
  template: string; template_name: string; source: string; checked: string; version: string; template_notes: string[];
  wording: FileRow | null; periods: { id: number; start: string; end: string; now: boolean }[];
}
export const ACCEPT = "application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif";
export function size(bytes: number): string {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
