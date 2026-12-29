/* "Share": makes a picture of a map to post as a story or in a chat, and hands it to the
   phone's share sheet (or saves it, where there is none). The picture is drawn here, in
   the browser; nothing about it is stored or sent by Vagemo. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Icon } from "@/components/Icon";
import { report } from "@/lib/errors";
import { notify } from "@/lib/router";
import { drawCard, SIZES, type CardSpec, type Size } from "@/lib/sharecard";
import { loadWorld } from "@/lib/world";
import grainUrl from "../../assets/grain.png";
import { LogoMark } from "./LogoMark";
import { t } from "../../i18n";
import "../../styles/share.css";

interface Props {
  /** The picture for a choice (a year, say); `null` when there are no choices. */
  build: (choice: string | null) => Omit<CardSpec, "site" | "rtl">;
  /** Choices offered above the picture, the first one picked to begin with. */
  choices?: { key: string; label: string }[];
  /** The saved file's name, without ".png". */
  filename: string;
  label?: string;
  /** Something to think about before posting, said under the picture. */
  note?: string;
  /** More to hand out with the picture, under it: a link, say. */
  children?: ReactNode;
}

const image = (url: string) => new Promise<HTMLImageElement | undefined>((done) => {
  const img = new Image();
  img.onload = () => done(img);
  img.onerror = () => done(undefined);  // the picture is fine without its grain
  img.src = url;
});

export function ShareCard({ build, choices, filename, label, note, children }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [open, setOpen] = useState(false);
  const [size, setSize] = useState<Size>("story");
  const [choice, setChoice] = useState<string | null>(choices?.[0]?.key ?? null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!open) return;
    let on = true;
    setReady(false);
    (async () => {
      try {
        const [world, grain] = await Promise.all([
          loadWorld(), image(grainUrl),
          document.fonts.load('700 40px "Courier Prime"'), document.fonts.load('500 30px "IBM Plex Sans"'),
        ]);
        const el = canvas.current;
        if (!on || !el) return;
        [el.width, el.height] = SIZES[size];
        const spec = { ...build(choice), site: location.host.replace(/^(app|www)\./, ""), rtl: document.documentElement.dir === "rtl" };
        drawCard(el.getContext("2d")!, spec, size, world, grain);
        setReady(true);
      } catch (err) {
        report(err);
        if (on) setFailed(true);
      }
    })();
    return () => { on = false; };
  }, [open, size, choice]);  // eslint-disable-line react-hooks/exhaustive-deps -- drawn again when a choice changes, not on every render

  const show = () => { setFailed(false); setOpen(true); dialog.current?.showModal(); };
  const file = () => new Promise<File>((done, fail) => canvas.current!.toBlob(
    (blob) => (blob ? done(new File([blob], `${filename}.png`, { type: "image/png" })) : fail(new Error("No picture"))), "image/png"));

  const save = async () => {
    const f = await file();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(f);
    a.download = f.name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  const share = async () => {
    try {
      const f = await file();
      if (navigator.canShare?.({ files: [f] })) await navigator.share({ files: [f] });
      else { await save(); notify(t("Saved to your downloads. Add it to your story or a chat from there."), "info"); }
    } catch (err) {
      if ((err as Error).name !== "AbortError") { report(err); notify(t("The picture couldn't be shared. Try saving it instead."), "error"); }
    }
  };

  return (
    <>
      <button type="button" className="button secondary small share-open" onClick={show}><Icon name="share" />{label ?? t("Share")}</button>
      <dialog ref={dialog} className="share" aria-label={t("Share a picture")} onClose={() => setOpen(false)}
        onClick={(e) => { if (e.target === dialog.current) dialog.current?.close(); }}>
        <div className="share-in">
          <div className="share-head">
            <h2>{t("Share a picture")}</h2>
            <button type="button" className="share-close" onClick={() => dialog.current?.close()} aria-label={t("Close")}><Icon name="close" /></button>
          </div>
          <div className="share-pick">
            <div role="group" aria-label={t("Shape")}>
              <button type="button" className="been-chip" aria-pressed={size === "story"} onClick={() => setSize("story")}>{t("Story")}</button>
              <button type="button" className="been-chip" aria-pressed={size === "square"} onClick={() => setSize("square")}>{t("Square")}</button>
            </div>
            {choices && choices.length > 1 && (
              <select value={choice ?? ""} onChange={(e) => setChoice(e.target.value)} aria-label={t("What to show")}>
                {choices.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </select>
            )}
          </div>
          <div className={`share-view ${size}`} aria-busy={!ready}>
            {open && <canvas ref={canvas} role="img" aria-label={t("The picture to share")} />}
            {open && !ready && !failed && <div className="map-wait"><LogoMark working late size={40} /></div>}
            {failed && <p className="muted">{t("The picture couldn't be made. Try again in a moment.")}</p>}
          </div>
          <div className="share-go">
            <button type="button" className="button" disabled={!ready} onClick={share}>{t("Share")}</button>
            <button type="button" className="button secondary" disabled={!ready} onClick={save}>{t("Save picture")}</button>
          </div>
          {note && <p className="small share-note">{note}</p>}
          {children}
          <p className="muted small">{t("The picture is made on your device. Only what's on it is shared, and only where you post it.")}</p>
        </div>
      </dialog>
    </>
  );
}
