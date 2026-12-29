/* A button that opens a small panel: under the button on a wide screen, a
   sheet from the bottom on a phone. Escape, a tap outside and Done close it. */
import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";
import { t } from "../../i18n";
import "../../styles/popup.css";

/** Where typing in a field would bring up a keyboard over the panel. */
export const touch = () => matchMedia("(max-width: 760px), (pointer: coarse)").matches;

export function Popup({ label, title, className = "", panelClass = "", children, footer, onOpen, back = false }: {
  /** What the button says, and what the panel is called. */
  label: ReactNode; title: string; className?: string; panelClass?: string;
  children: ReactNode; footer?: ReactNode; onOpen?: () => void;
  /** Drawn anew after a choice closed it: the button takes the focus back. */
  back?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => { if (back) button.current?.focus({ preventScroll: true }); }, [back]);
  const close = useCallback((back = true) => { setOpen(false); if (back) button.current?.focus({ preventScroll: true }); }, []);

  useEffect(() => {
    if (!open) return;
    const first = touch() ? null : panel.current?.querySelector<HTMLElement>("[data-focus]");
    (first ?? panel.current)?.focus({ preventScroll: true });
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") { ev.stopPropagation(); close(); } };
    const outside = (ev: Event) => { if (!root.current?.contains(ev.target as Node)) close(false); };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [open, close]);

  return (
    <div className="popup" ref={root}>
      <button type="button" ref={button} className={`chip ${className}`} aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined}
        onClick={() => { if (!open) onOpen?.(); setOpen(!open); }}>
        {label}
      </button>
      {open && (
        <>
          <div className="popup-scrim" aria-hidden="true" onClick={() => close()} />
          <div className={`popup-panel ${panelClass}`} id={id} ref={panel} role="dialog" aria-label={title} tabIndex={-1}>
            <div className="popup-body">{children}</div>
            <div className="popup-foot">
              {footer}
              <button type="button" className="button small popup-done" onClick={() => close()}>{t("Done")}</button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
