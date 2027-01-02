/* The logo while something is on its way: the dots of its route appear one
   after another, the place you are going swells a little, a rest, and again.
   Still, it is the ordinary logo. Decoration only: the words beside it say
   what is going on. The movement is in styles/shell.css, and the page's first
   opening (templates/app.html) draws the same. */
import { useEffect, useState, useSyncExternalStore } from "react";
import { Logo } from "../../logo";

/** One round of the movement, as in shell.css. */
const ROUND = 2000;

/* How many logos stand for something on this page that is being worked on. */
let others = 0;
const listeners = new Set<() => void>();
const count = (by: number) => { others += by; listeners.forEach((l) => l()); };
export const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

/** Whether something on the page moves for work under way. */
export const working = () => others > 0;
/** One more does; what comes back says that it no longer does. */
export const standFor = () => { count(1); return () => count(-1); };

interface Props {
  working: boolean;
  /** In pixels; without it, the size of the text around it. */
  size?: number;
  /** Shows up only once the wait is long enough to notice. */
  late?: boolean;
}

export function LogoMark({ working, size, late }: Props) {
  useEffect(() => (working ? standFor() : undefined), [working]);
  return <Drawn working={working} size={size} late={late} />;
}

/** The logo in the header: still while another one on the page moves. */
export function HeaderMark({ working }: { working: boolean }) {
  const busy = useSyncExternalStore(subscribe, () => others > 0);
  return <Drawn working={working && !busy} />;
}

function Drawn({ working, size, late }: Props) {
  // A round that has begun ends, so that it never stops with a jerk.
  const [moving, setMoving] = useState(working);
  if (working && !moving) setMoving(true);
  useEffect(() => {
    if (working || !moving) return;
    // The logo may not be on the screen, and then no round ever ends.
    const timer = setTimeout(() => setMoving(false), ROUND);
    return () => clearTimeout(timer);
  }, [working, moving]);
  const mark = moving ? <Moving onRound={() => { if (!working) setMoving(false); }} /> : <Logo />;
  if (!size && !late) return mark;
  return <span className={late ? "mark late" : "mark"} style={size ? { fontSize: `${size / 1.3}px` } : undefined}>{mark}</span>;
}

/** The logo's own drawing, with each dot of the route by itself. */
function Moving({ onRound }: { onRound: () => void }) {
  return (
    <svg className="logo moving" viewBox="0 0 64 64" aria-hidden="true">
      <rect x="3" y="3" width="58" height="58" rx="12" fill="none" stroke="currentColor" strokeWidth="4" />
      {[1, 2, 3, 4].map((n) => (
        <path key={n} className={`dot-${n}`} d="M17 46C19 26 34 17 47 21" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" strokeDasharray="1 99" strokeDashoffset={-9 * n} />
      ))}
      <circle cx="17" cy="46" r="5" fill="currentColor" />
      <circle className="there" cx="47" cy="21" r="5.5" fill="var(--accent, #a3311f)" onAnimationIteration={onRound} />
    </svg>
  );
}
