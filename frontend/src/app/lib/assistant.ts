/* Talking to the assistant: one hook shared by its page and the dock.
   Questions are answered in the background on the server, so sending posts
   and then the hook polls until the answer is in. */
import { useCallback, useEffect, useRef, useState } from "react";
import { notify, useShared } from "./router";
import { t } from "../../i18n";

export interface Thing { kind: string; id: number; label: string }
export interface Made { id: number; action: string; kind: string; label: string; undone: boolean }
export interface Turn { id: number; asked: string; reply: string; status: "working" | "done" | "failed"; error: string; context: string[]; changes: Made[] }
export interface ChatState {
  chat: number | null; title: string;
  chats: { id: number; title: string; working: boolean }[];
  turns: Turn[]; working: boolean; blocked: string; full: boolean; usage: number;
}

export const EMPTY: ChatState = { chat: null, title: "", chats: [], turns: [], working: false, blocked: "", full: false, usage: 0 };

export function useAssistant(first: ChatState | null, chat: number | null) {
  const { csrf } = useShared();
  const [state, setState] = useState<ChatState>(first ?? { ...EMPTY, chat });
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(first !== null);
  const open = useRef<number | null>(first ? first.chat : chat);
  open.current = state.chat;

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
  const act = async (path: string, body: unknown) => {
    setBusy(true);
    try { setState(await call(path, body) as ChatState); return true; }
    catch (e) { notify((e as Error).message); return false; }
    finally { setBusy(false); }
  };
  const load = useCallback(async (id: number | null) => {
    try { setState(await call(`/assistant/state/${id ? `?chat=${id}` : ""}`) as ChatState); }
    catch { /* a blip: the next poll or action tries again */ }
    setLoaded(true);
  }, [call]);

  // The page gives the first state; the dock asks for it.
  useEffect(() => {
    if (first === null) void load(chat);
    // Once, when the dock opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!state.working) return;
    const timer = setInterval(() => { void load(open.current); }, 1500);
    return () => clearInterval(timer);
  }, [state.working, load]);

  return {
    state, busy, loaded,
    show: (next: ChatState) => setState(next),
    open: (id: number | null) => (id ? load(id) : (setState((s) => ({ ...EMPTY, chats: s.chats, blocked: s.blocked, usage: s.usage })), Promise.resolve())),
    send: (text: string, context: Thing[]) => act("/assistant/send/", { text, chat: state.chat, context }),
    again: (turn: number) => act("/assistant/send/", { again: turn }),
    undo: (id: number) => act(`/assistant/undo/${id}/`, { chat: state.chat }),
    remove: (id: number) => act(`/assistant/${id}/delete/`, {}),
    things: async () => ((await call("/assistant/things/")) as { things: Thing[] }).things,
  };
}
export type Assistant = ReturnType<typeof useAssistant>;
