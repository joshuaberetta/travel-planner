/* Where a phone's keyboard is. It covers the page rather than making it smaller,
   so what sticks to the bottom would lie behind it: --keyboard, on the page's
   root, is how much of the bottom it covers. */
import { type RefObject, useEffect } from "react";

const touch = () => typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches;
/** Whether the keyboard comes up by itself only when someone taps. */
export const taps = touch;

/** While the box is written in. Folding the keyboard away leaves the box, on phones that don't do so themselves. */
export function useKeyboard(box: RefObject<HTMLElement | null>, on: boolean) {
  useEffect(() => {
    const view = window.visualViewport, root = document.documentElement;
    if (!on || !view || !touch()) return;
    let least = view.height;
    // Someone reading the last message keeps it in sight, right above the box.
    const keep = (change: () => void) => {
      const page = document.documentElement, end = () => page.scrollHeight - window.innerHeight;
      const there = end() - window.scrollY < 120;
      change();
      if (there) window.scrollTo(0, end());
    };
    let covered = "";
    const look = () => {
      if (view.scale > 1.05) return;  // zoomed in: not the keyboard
      least = Math.min(least, view.height);
      if (view.height - least > 120 && document.activeElement === box.current) { box.current?.blur(); return; }
      const now = `${Math.max(0, Math.round(window.innerHeight - view.height - view.offsetTop))}px`;
      if (now === covered) return;
      covered = now;
      keep(() => root.style.setProperty("--keyboard", now));
    };
    look();
    // The same when the box grows: a long message, or the list to attach from.
    const foot = box.current?.closest<HTMLElement>(".chat-foot");
    let tall = foot?.offsetHeight ?? 0;
    const grows = new ResizeObserver(() => {
      const more = (foot?.offsetHeight ?? 0) - tall, page = document.documentElement;
      tall += more;
      const end = page.scrollHeight - window.innerHeight;
      if (more > 0 && end - window.scrollY < 120 + more) window.scrollTo(0, end);
    });
    if (foot) grows.observe(foot);
    view.addEventListener("resize", look);
    view.addEventListener("scroll", look);
    return () => {
      grows.disconnect();
      view.removeEventListener("resize", look);
      view.removeEventListener("scroll", look);
      keep(() => root.style.removeProperty("--keyboard"));
    };
  }, [box, on]);
}
