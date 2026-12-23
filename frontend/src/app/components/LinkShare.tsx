/* A link to hand out: shown to copy, with buttons for the share sheet and WhatsApp. */
import type { ReactNode } from "react";
import { Icon } from "@/components/Icon";
import { notify } from "@/lib/router";
import { t } from "../../i18n";
import "../../styles/share.css";

export const copyLink = (url: string) => navigator.clipboard.writeText(url).then(
  () => notify(t("Link copied."), "success"),
  () => notify(t("Couldn't copy. Select the link and copy it yourself."), "error"),
);

/** `text` goes with the link where the app it is sent through shows one. `children`: more actions, after the buttons. */
export function LinkShare({ label, url, title, text, children }: { label: string; url: string; title: string; text: string; children?: ReactNode }) {
  const send = () => { navigator.share({ title, text, url }).catch(() => undefined); };
  const can = "share" in navigator;
  return (
    <div className="link-share">
      <label>{label}<input readOnly value={url} dir="ltr" onFocus={(e) => e.currentTarget.select()} /></label>
      <div className="link-share-go">
        {can && <button type="button" className="button" onClick={send}><Icon name="share" />{t("Send")}</button>}
        <button type="button" className={can ? "button secondary" : "button"} onClick={() => copyLink(url)}>{t("Copy link")}</button>
        <a className="button secondary" href={`https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`} target="_blank" rel="noopener noreferrer">WhatsApp</a>
        {children}
      </div>
    </div>
  );
}
