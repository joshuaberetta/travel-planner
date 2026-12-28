/* Asking before something that matters: `await ask(question, act)`, answered in
   the app's own dialog (components/Ask.tsx) rather than the browser's. */
export interface Question {
  title: string;
  /** What follows from it, if the question says more than what is asked. */
  detail: string;
  /** What the button does, in words: "Remove", never "OK". */
  act: string;
  /** It takes something away: the button is red and Cancel is chosen first. */
  danger: boolean;
}

/** "Remove Kit? They lose access." → the question, and the rest. A question
    mark inside a quoted name doesn't end the question. French puts a space
    before the mark: it never starts a line of its own. */
export function split(words: string): { title: string; detail: string } {
  const text = words.replace(/ (?=\?)/g, "\u00a0");
  for (const mark of text.matchAll(/[?؟]\s+/g)) {
    const title = text.slice(0, mark.index + 1);
    const open = (title.match(/[“«]/g) ?? []).length, closed = (title.match(/[”»]/g) ?? []).length;
    if (open === closed) return { title, detail: text.slice(mark.index).slice(1).trim() };
  }
  return { title: text, detail: "" };
}

let current: { question: Question; answer: (yes: boolean) => void } | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

export function ask(text: string, act: string, danger = false): Promise<boolean> {
  current?.answer(false);
  return new Promise((answer) => {
    current = { question: { ...split(text), act, danger }, answer };
    emit();
  });
}

export function answer(yes: boolean) {
  const asked = current;
  current = null;
  emit();
  asked?.answer(yes);
}

export const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
export const asked = () => current?.question ?? null;
