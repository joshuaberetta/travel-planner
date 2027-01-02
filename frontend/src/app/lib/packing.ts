/* One packing list on screen. A tap shows at once and is sent after it; what is
   sent goes one at a time, in order. The server's answer is the whole list, and
   counts only when nothing newer is on its way. */
import { useCallback, useEffect, useRef, useState } from "react";
import { t } from "../../i18n";
import { notify, nowWorks, useShared } from "./router";

export interface Item { id: number; name: string; quantity: number | null; group: string; packed: boolean }
type Sent = Record<string, string>;

export function usePacking(path: string, first: Item[]) {
  const { csrf } = useShared();
  const [rows, setRows] = useState(first);
  const waiting = useRef(0), line = useRef<Promise<unknown>>(Promise.resolve());
  useEffect(() => { if (!waiting.current) setRows(first); }, [first]);

  /** Whether it was saved. `now`: how the list looks until the answer is there. */
  const send = useCallback((data: Sent, now?: (rows: Item[]) => Item[]): Promise<boolean> => {
    waiting.current++;
    if (now) setRows(now);
    const run = async () => {
      let said: { rows?: Item[]; error?: string } = {}, ok = false;
      try {
        const response = await fetch(path, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf }, body: new URLSearchParams(data) });
        said = await response.json() as typeof said;
        ok = response.ok;
      } catch { /* said below */ }
      waiting.current--;
      if (ok) nowWorks();
      else {
        notify(said.error ?? t("That didn't reach Vagemo, so it isn't saved. Check your connection and try again."));
        // Without the server's list: back to how it was before this one change.
        if (!said.rows && data.do === "tick") setRows((all) => all.map((i) => (String(i.id) === data.item ? { ...i, packed: data.packed !== "1" } : i)));
      }
      if (said.rows && !waiting.current) setRows(said.rows);
      return ok;
    };
    const next = line.current.then(run);
    line.current = next;
    return next;
  }, [path, csrf]);
  return { rows, send };
}
