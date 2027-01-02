/* Vee's page on a phone is one column over the whole screen: the conversation
   scrolls inside it and the box to write in is its last row, so the document
   itself never scrolls (styles/account.css). A phone's keyboard covers the
   page and doesn't make it smaller. While someone writes, the column is put
   where the keyboard leaves room: --seen-top and --seen-height, on the root.

   It only ever follows what the browser shows (visualViewport). It never
   scrolls the document, and doesn't ask window.innerHeight: an iPhone moves
   the page itself to show the box and changes that number on the way, and
   answering one with the other made the page jump to and fro without end. */
import { type RefObject, useEffect } from "react";

const touch = () => typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches;
/** Whether the keyboard comes up by itself only when someone taps. */
export const taps = touch;

/** While the box is written in. */
export function useKeyboard(box: RefObject<HTMLElement | null>, on: boolean) {
  useEffect(() => {
    const view = window.visualViewport, style = document.documentElement.style;
    if (!on || !view || !touch()) return;
    let least = view.height, frame = 0, rest = 0, was = "";
    const put = () => {
      frame = 0;
      if (view.scale > 1.05) return;  // zoomed in: not the keyboard
      const top = Math.max(0, Math.round(view.offsetTop)), height = Math.round(view.height);
      if (`${top} ${height}` === was) return;
      was = `${top} ${height}`;
      style.setProperty("--seen-top", `${top}px`);
      style.setProperty("--seen-height", `${height}px`);
    };
    // Folding the keyboard away leaves the box, on phones that don't do so themselves.
    const folded = () => { if (view.scale <= 1.05 && view.height - least > 120 && document.activeElement === box.current) box.current?.blur(); };
    const look = () => {
      if (view.scale <= 1.05) least = Math.min(least, view.height);
      if (!frame) frame = requestAnimationFrame(put);
      clearTimeout(rest);
      rest = window.setTimeout(folded, 250);
    };
    look();
    view.addEventListener("resize", look);
    view.addEventListener("scroll", look);
    return () => {
      view.removeEventListener("resize", look);
      view.removeEventListener("scroll", look);
      cancelAnimationFrame(frame);
      clearTimeout(rest);
      style.removeProperty("--seen-top");
      style.removeProperty("--seen-height");
    };
  }, [box, on]);
}

/** What scrolls around el: a column of its own, or the page. */
export function scrollerOf(el: HTMLElement | null): HTMLElement | null {
  const column = el?.closest<HTMLElement>(".assistant");
  return column && getComputedStyle(column).overflowY === "auto" ? column : document.scrollingElement as HTMLElement | null;
}

/** Someone reading the last message keeps it in sight when the keyboard takes room or the box grows. */
export function useStayAtEnd(foot: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const column = foot.current?.closest<HTMLElement>(".assistant");
    if (!column || typeof ResizeObserver === "undefined") return;
    let end = false;
    const look = () => { end = column.scrollHeight - column.clientHeight - column.scrollTop < 40; };
    const grows = new ResizeObserver(() => { if (end && scrollerOf(column) === column) column.scrollTop = column.scrollHeight; });
    grows.observe(column);
    grows.observe(foot.current!);
    column.addEventListener("scroll", look, { passive: true });
    return () => { grows.disconnect(); column.removeEventListener("scroll", look); };
  }, [foot]);
}
