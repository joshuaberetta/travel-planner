/* The word of caution about Vee: in full before someone's first message, then one
   short line with the first message of each day, by the clock they look at. The
   full text is always one tap away, behind the button at the top. Kept in this
   browser, for each person who signs in to it. */
const key = (person: number) => `vee-told-${person}`;
const today = () => { const d = new Date(); return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`; };
function last(person: number) { try { return localStorage.getItem(key(person)); } catch { return null; } }

/** Nobody wrote to Vee as this person here yet. */
export const firstTime = (person: number) => last(person) === null;

/** A message went out. Says whether it is the day's first. */
export function wrote(person: number): boolean {
  const first = last(person) !== today();
  try { localStorage.setItem(key(person), today()); } catch { /* private mode: it is said again */ }
  return first;
}
