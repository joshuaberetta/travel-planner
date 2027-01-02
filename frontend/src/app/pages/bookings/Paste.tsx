/* Paste a confirmation: its text is read into drafts to check. This page waits while
   that happens, and has the box again when it didn't work. */
import { useEffect } from "react";
import { Back } from "@/components/bits";
import { LogoMark } from "@/components/LogoMark";
import { Form, reload } from "@/lib/router";
import { t } from "../../../i18n";

export function PasteBox({ url, text = "", error = "" }: { url: string; text?: string; error?: string }) {
  return (
    <Form action={url} className="form">
      <p className="muted small">{t("Copy the text of a booking email or page and paste it here. You check what was read before anything is saved.")}</p>
      {error && <p className="error" role="alert">{error}</p>}
      <textarea name="text" rows={8} dir="auto" required defaultValue={text} aria-label={t("Text of the confirmation")} />
      <p className="muted small">{t("The text goes to our AI provider to be read. Numbers of cards, passports and identity cards are taken out first, and we don't keep the text. It uses a little of this month's AI allowance.")}</p>
      <div className="form-actions"><button type="submit" className="button">{t("Read it")}</button></div>
    </Form>
  );
}

interface Props { text: string; error: string; waiting: boolean; paste_url: string; form_url: string }

export default function Paste({ text, error, waiting, paste_url, form_url }: Props) {
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => { void reload(); }, 2500);
    return () => clearInterval(timer);
  }, [waiting]);

  return (
    <div className="narrow">
      <Back href={form_url}>{t("New booking")}</Back>
      <h1>{t("Paste a confirmation")}</h1>
      {waiting
        ? <p className="card under-way" role="status"><LogoMark working size={22} /><span>{t("Reading it… This takes a few seconds.")}</span></p>
        : <div className="card"><PasteBox url={paste_url} text={text} error={error} /></div>}
    </div>
  );
}
