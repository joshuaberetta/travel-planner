/* A picture of a receipt, and the same picture large over the page: to fit the
   screen, larger at a tap, closed by the cross, a press beside it, Escape or Back. */
import { type CSSProperties, type MouseEvent, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";
import { overlay } from "../lib/router";
import "../../styles/receipt.css";
import { t } from "../../i18n";

export interface ReceiptFile { url: string; name?: string; /** Its size in pixels; 0 when the file can't be read. */ width?: number; height?: number; pdf?: boolean; /** A ticket or another paper, not a receipt: a PDF opens in the browser. */ document?: boolean }

const TALLEST = 384;  // 24rem

function Viewer({ file, alt, close }: { file: ReceiptFile; alt: string; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const leave = useRef(() => {});
  const [zoomed, setZoomed] = useState(false);
  const [size, setSize] = useState({ width: file.width ?? 0, height: file.height ?? 0 });
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    if (!dialog.current?.open) dialog.current?.showModal();
    const [ask, drop] = overlay(close);
    leave.current = ask;
    return () => { drop(); before?.focus({ preventScroll: true }); };
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps -- once, as it opens

  // Larger around the place that was pressed.
  const zoom = (ev: MouseEvent<HTMLButtonElement>) => {
    const box = ev.currentTarget.getBoundingClientRect();
    const [x, y] = ev.detail ? [(ev.clientX - box.left) / box.width, (ev.clientY - box.top) / box.height] : [0.5, 0];
    const button = ev.currentTarget;
    setZoomed(!zoomed);
    if (!zoomed) requestAnimationFrame(() => {
      const el = area.current;
      if (!el) return;
      const to = button.getBoundingClientRect(), from = el.getBoundingClientRect();
      el.scrollBy(to.left + to.width * x - (from.left + from.width / 2), to.top + to.height * y - (from.top + from.height / 2));
    });
  };

  return createPortal(
    <dialog ref={dialog} className="viewer" aria-label={alt} onCancel={(ev) => { ev.preventDefault(); leave.current(); }}>
      <div className="viewer-bar">
        <a className="viewer-act" href={file.url} download={file.name || "receipt.jpg"}><Icon name="download" />{t("Download")}</a>
        <button type="button" className="viewer-act" onClick={() => leave.current()} aria-label={t("Close")}><Icon name="close" /></button>
      </div>
      <div ref={area} className={zoomed ? "viewer-area zoomed" : "viewer-area"} dir="ltr" onClick={(ev) => { if (ev.target === ev.currentTarget) leave.current(); }}>
        {failed ? <p className="viewer-none">{file.document ? t("This file can't be shown") : t("This receipt can't be shown")}</p> : (
          <button type="button" className="viewer-picture" onClick={zoom} aria-pressed={zoomed} aria-label={zoomed ? t("Make it smaller") : t("Make it larger")}
            style={{ "--w": size.width || undefined, "--h": size.height || undefined } as CSSProperties}>
            <img src={file.url} alt={alt} onError={() => setFailed(true)}
              onLoad={(ev) => setSize({ width: ev.currentTarget.naturalWidth, height: ev.currentTarget.naturalHeight })} />
          </button>
        )}
      </div>
    </dialog>, document.body);
}

/** `look`: the whole picture as wide as there is room ("page"), a preview beside
    a form ("side"), or a small square in a list ("small"). */
export function Receipt({ file, alt, look }: { file: ReceiptFile; alt: string; look: "page" | "side" | "small" }) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(file.width === 0);
  const { width = 0, height = 0 } = file;
  if (failed) return <span className={`receipt-none in-${look}`}>{file.document ? t("This file can't be shown") : t("This receipt can't be shown")}</span>;
  // Its room is kept before it loads, and a small picture grows to twice its size at most.
  const most = look === "side" ? 144 : TALLEST;
  const wide = width && height ? Math.min(width * 2, (most * width) / height, look === "side" ? most : Infinity) : 0;
  const style = look !== "small" && wide ? { width: `${wide / 16}rem`, aspectRatio: `${width} / ${height}` } : undefined;
  return (
    <>
      <button type="button" className={`receipt-picture in-${look}`} style={style} onClick={() => setOpen(true)} aria-haspopup="dialog">
        <img src={file.url} alt={alt} loading="lazy" onError={() => setFailed(true)} />
      </button>
      {open && <Viewer file={file} alt={alt} close={() => setOpen(false)} />}
    </>
  );
}

export const receiptAlt = (n: number, of: string) => t("Receipt {n} for {what}", { n, what: of });

/** All receipts of one cost, or the papers of a booking, on the page where it is read. */
export function Receipts({ list, of, heading }: { list: ReceiptFile[]; of: string; heading?: string }) {
  return (
    <section className="card receipts" aria-labelledby="receipts">
      <h2 id="receipts">{heading ?? t("Receipts")}</h2>
      <div className={list.filter((r) => !r.pdf).length > 1 ? "receipt-row several" : "receipt-row"}>
        {list.map((r, i) => r.pdf
          ? <PdfLink key={r.url} file={r} />
          : <Receipt key={r.url} file={r} alt={r.document ? r.name || of : receiptAlt(i + 1, of)} look="page" />)}
      </div>
    </section>
  );
}

/** A receipt is a file to download. A ticket opens in the browser, with its download beside it. */
export const PdfLink = ({ file }: { file: ReceiptFile }) => (file.document
  ? <span className="receipt-pdf"><Icon name="page" /><a href={file.url} target="_blank" rel="noreferrer" dir="auto">{file.name || t("Open the file")}</a> <a className="receipt-down" href={`${file.url}?download=1`} aria-label={t("Download {name}", { name: file.name ?? "" })}><Icon name="download" /></a></span>
  : <a className="receipt-pdf" href={file.url} download={file.name || "receipt.pdf"}><Icon name="page" /><span dir="auto">{file.name || t("Receipt")}</span></a>);
