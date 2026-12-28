import { useEffect, useRef, useSyncExternalStore } from "react";
import { t } from "../../i18n";
import { answer, asked, subscribe } from "../lib/ask";

/** The one dialog that asks before something is removed or can't be undone.
    Escape, Cancel, a press outside it and the Back button all mean no. */
export function Ask() {
  const question = useSyncExternalStore(subscribe, asked);
  const dialog = useRef<HTMLDialogElement>(null);
  const first = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const box = dialog.current;
    if (!question || !box) return;
    const before = document.activeElement as HTMLElement | null;
    if (!box.open) box.showModal();
    first.current?.focus();
    const no = () => answer(false);
    addEventListener("popstate", no);
    // Back to the button that was pressed, if it is still there.
    return () => { removeEventListener("popstate", no); before?.focus({ preventScroll: true }); };
  }, [question]);

  if (!question) return null;
  return (
    <dialog ref={dialog} className="ask" role="alertdialog" aria-labelledby="ask-title"
      aria-describedby={question.detail ? "ask-detail" : undefined}
      onCancel={(ev) => { ev.preventDefault(); answer(false); }}
      onClick={(ev) => { if (ev.target === dialog.current) answer(false); }}>
      <div className="ask-in">
        <h2 id="ask-title">{question.title}</h2>
        {question.detail && <p id="ask-detail">{question.detail}</p>}
        <div className="ask-buttons">
          <button type="button" className="button secondary" ref={question.danger ? first : undefined} onClick={() => answer(false)}>{t("Cancel")}</button>
          <button type="button" className={question.danger ? "button danger" : "button"} ref={question.danger ? undefined : first} onClick={() => answer(true)}>{question.act}</button>
        </div>
      </div>
    </dialog>
  );
}
