/* Speaking a message instead of typing it, with the browser's own speech
   recognition. The app never gets the sound, only the words, and only puts
   them in the box: sending stays a tap of its own. */
import { useCallback, useEffect, useRef, useState } from "react";
import { language } from "../../i18n";

interface Heard { readonly length: number; readonly [i: number]: { readonly [i: number]: { transcript: string } } }
interface Recognition {
  lang: string; continuous: boolean; interimResults: boolean;
  onstart: (() => void) | null; onend: (() => void) | null;
  onresult: ((ev: { results: Heard }) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  start: () => void; abort: () => void;
}
type Maker = new () => Recognition;

const maker = (): Maker | undefined => {
  const w = window as unknown as { SpeechRecognition?: Maker; webkitSpeechRecognition?: Maker };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
};
export const canSpeak = () => !!maker();

const QUIET = 4000; // ms without a word, then it stops by itself
const VOICES: Record<string, string> = { en: "en-GB", fr: "fr-FR", es: "es-ES", ar: "ar-SA" };

/** The app's language, in the person's own variety of it where the browser says so. */
export function voice(app: string, preferred: readonly string[]): string {
  return preferred.find((l) => l.toLowerCase().startsWith(`${app}-`)) ?? VOICES[app] ?? app;
}

/** What was heard so far. Some phones repeat the words so far in every new part: those replace, not add. */
export function words(results: Heard): string {
  let said = "";
  for (let i = 0; i < results.length; i++) {
    const part = results[i][0].transcript.trim();
    said = part.toLowerCase().startsWith(said.toLowerCase()) ? part : `${said} ${part}`;
  }
  return said.trim();
}

export type Trouble = "" | "refused" | "failed" | "silent";

/** `put` gets the whole text of the box: what was there, then what is said. */
export function useSpeech(put: (text: string) => void) {
  const [state, setState] = useState<"off" | "starting" | "listening">("off");
  const [trouble, setTrouble] = useState<Trouble>("");
  const running = useRef<{ rec: Recognition; before: string } | null>(null);
  const timer = useRef(0);
  const latest = useRef(put);
  useEffect(() => { latest.current = put; });

  const end = useCallback(() => {
    window.clearTimeout(timer.current);
    const was = running.current;
    running.current = null; // from here on nothing it still hears is written
    setState("off");
    was?.rec.abort();
    return was;
  }, []);
  /** Stop, and put the box back as it was. */
  const cancel = useCallback(() => {
    const was = end();
    if (was) latest.current(was.before);
  }, [end]);

  const start = useCallback((before: string) => {
    const Maker = maker();
    if (!Maker || running.current) return;
    setTrouble("");
    const rec = new Maker();
    const mine = () => running.current?.rec === rec;
    let started = false, heard = false;
    const quiet = () => { window.clearTimeout(timer.current); timer.current = window.setTimeout(end, QUIET); };
    const fail = (why: Trouble) => { if (!mine()) return; end(); setTrouble(why); };
    rec.lang = voice(language().split("-")[0], navigator.languages ?? []);
    rec.continuous = true;
    rec.interimResults = true;
    rec.onstart = () => { if (mine()) { started = true; setState("listening"); quiet(); } };
    rec.onresult = (ev) => {
      if (!mine()) return;
      const said = words(ev.results);
      if (!said) return;
      heard = true;
      quiet();
      latest.current(before.trim() ? `${before.trimEnd()} ${said}` : said);
    };
    rec.onerror = (ev) => fail(ev.error === "not-allowed" ? "refused" : ev.error === "no-speech" ? "silent" : ev.error === "aborted" ? "" : "failed");
    rec.onend = () => fail(heard ? "" : started ? "silent" : "failed");
    running.current = { rec, before };
    setState("starting");
    try { rec.start(); } catch { fail("failed"); }
  }, [end]);

  useEffect(() => () => { end(); }, [end]);
  return { state, trouble, start, stop: end, cancel };
}
