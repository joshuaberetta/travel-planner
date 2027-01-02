/* Talking to the assistant: one hook shared by its page and the dock.
   Questions are answered in the background on the server, so sending posts
   and then the hook polls until the answer is in. */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { notify, nowWorks, useRouter, useShared } from "./router";
import { t } from "../../i18n";

export interface Thing { kind: string; id: number; label: string }
export interface Made { id: number; action: string; kind: string; label: string; undone: boolean; url: string }
export interface Card { kind: string; id: number; title: string; when: string; url: string }
/** One of the person's expenses or bookings, in a line. */
export interface Entry { /** "expense:12" */ to: string; kind: "expense" | "booking"; label: string; when: string; url: string; /** What a file says differently. */ differs?: { what: string; saved: string; file: string }[] }
/** Something that was read in a file, and where it could go. `done`: where it went, or null if that is gone since. */
export interface Offer { n: number; for?: "expense" | "booking"; title?: string; details?: string[]; look?: string[]; options?: Entry[]; already?: string[]; can_add?: boolean; form?: string; done: Entry | null; /** It went there and was taken off since. */ removed?: boolean }
/** A photo or document that was sent. `there`: not deleted yet. */
export interface SentFile { id: number; name: string; there: boolean; what: string; offers: Offer[]; url?: string; pdf?: boolean; width?: number; height?: number }
export interface Turn { id: number; files?: SentFile[]; /** Written by Vee first: a notice, with no question above it. */ notice?: boolean; links?: { title: string; url: string; when: string; icon: string }[]; at: string; asked: string; reply: string; status: "waiting" | "working" | "done" | "failed"; error: string; context: string[]; changes: Made[]; items: Card[]; /** Answers to tap, sent as one's own message. */ replies: string[] }
export interface ChatState { turns: Turn[]; /** The first of what Vee wrote that wasn't read yet. */ unread?: number | null; /** There is more, further back. */ more: boolean; working: boolean; blocked: string; /** Photos and documents can be sent: they go on expenses and bookings. */ takes_files?: boolean; usage: number; /** The plans, when a larger one has more of the assistant. */ more_on: string }

export const EMPTY: ChatState = { turns: [], more: false, working: false, blocked: "", usage: 0, more_on: "" };

/** The newest part of the conversation as the server has it now, behind what
    was scrolled back to before. */
export function newest(now: ChatState, next: ChatState): ChatState {
  const first = next.turns[0]?.id;
  const older = first === undefined ? [] : now.turns.filter((turn) => turn.id < first);
  return older.length ? { ...next, turns: [...older, ...next.turns], more: now.more } : next;
}

/** Put the part before it in front. */
export function further(now: ChatState, older: ChatState): ChatState {
  const first = now.turns[0]?.id ?? Infinity;
  return { ...now, turns: [...older.turns.filter((turn) => turn.id < first), ...now.turns], more: older.more };
}

/** Where the clock is that the person looks at: "today" and "tonight" are theirs. */
const zone = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } };

/* Read since this page came: its marks in the menu, made with the page, go. */
let readOn: unknown = null;
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
export function useUnread(): boolean {
  const { page } = useRouter();
  const read = useSyncExternalStore(subscribe, () => readOn);
  return read !== page && !!page.shared.nav?.items.find((i) => i.key === "assistant")?.count;
}

/* On a phone Vee has a page and not a window over the one you are on: what that
   page was about comes along, as the window would have offered it. */
let along: Thing | null = null;
export const bringAlong = (about: Thing | null) => { along = about; };
export const broughtAlong = () => { const about = along; along = null; return about; };

export function useAssistant(first: ChatState | null) {
  const { csrf } = useShared();
  const [state, setState] = useState<ChatState>(first ?? EMPTY);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(first !== null);
  const reading = useRef(false);
  const failed = useRef(false);

  const call = useCallback(async (path: string, body?: unknown) => {
    const response = await fetch(path, {
      method: body === undefined ? "GET" : "POST", credentials: "same-origin",
      headers: body === undefined ? {} : { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || t("That didn't work. Try again in a moment."));
    return data;
  }, [csrf]);
  const act = async (path: string, body: unknown, change: (s: ChatState) => ChatState = (s) => s) => {
    setBusy(true);
    try { const next = await call(path, body) as ChatState; setState((now) => newest(change(now), next)); if (failed.current) nowWorks(); failed.current = false; return true; }
    catch (e) { failed.current = true; notify((e as Error).message); return false; }
    finally { setBusy(false); }
  };
  const load = useCallback(async () => {
    try { const next = await call("/assistant/state/") as ChatState; setState((now) => newest(now, next)); }
    catch { /* a blip: the next poll or action tries again */ }
    setLoaded(true);
  }, [call]);

  // The page gives the first state; the dock asks for it.
  useEffect(() => {
    if (first === null) void load();
    // Once, when the dock opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!state.working) return;
    const timer = setInterval(() => { void load(); }, 1500);
    return () => clearInterval(timer);
  }, [state.working, load]);

  // What Vee wrote is read once it is on the screen.
  const { page } = useRouter();
  useEffect(() => {
    if (!state.unread) return;
    void call("/assistant/seen/", {}).then(() => { readOn = page; listeners.forEach((l) => l()); }).catch(() => { /* still unread */ });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.unread, call]);

  const from = state.turns[0]?.id;
  const older = useCallback(async () => {
    if (reading.current || from === undefined) return;
    reading.current = true;
    try { const part = await call(`/assistant/state/?before=${from}`) as ChatState; setState((now) => further(now, part)); }
    catch (e) { notify((e as Error).message); }
    finally { reading.current = false; }
  }, [call, from]);

  return {
    state, busy, loaded, older,
    send: (text: string, context: Thing[], files: number[] = [], unread = false) => act("/assistant/send/", { text, context, files, unread, tz: zone() }),
    again: (turn: number) => act("/assistant/send/", { again: turn, tz: zone() }),
    // What is undone or deleted may be further back than what comes with the answer.
    undo: (id: number) => act(`/assistant/undo/${id}/`, {}, (s) => ({ ...s, turns: s.turns.map((turn) => ({ ...turn, changes: turn.changes.map((c) => (c.id === id ? { ...c, undone: true } : c)) })) })),
    remove: (id: number) => act(`/assistant/messages/${id}/delete/`, {}, (s) => ({ ...s, turns: s.turns.filter((turn) => turn.id !== id) })),
    clear: () => act("/assistant/clear/", {}),
    putFile: (id: number, where: { to: string; offer?: number; update?: boolean }) => act(`/assistant/files/${id}/put/`, where),
    dropFile: (id: number) => act(`/assistant/files/${id}/delete/`, {}),
    entries: useCallback(async (words: string) => ((await call(`/assistant/files/entries/?q=${encodeURIComponent(words)}`)) as { entries: Entry[] }).entries, [call]),
    things: async () => ((await call("/assistant/things/")) as { things: Thing[] }).things,
  };
}
export type Assistant = ReturnType<typeof useAssistant>;
