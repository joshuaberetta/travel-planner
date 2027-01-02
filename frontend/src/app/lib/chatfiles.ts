/* Photos and documents in the box of a message to Vee: chosen, dropped or
   pasted, uploaded one by one with their progress, and sent with the next
   message. Each is its owner's alone; what isn't attached goes after a day. */
import { useEffect, useRef, useState } from "react";
import { useShared } from "./router";
import type { SentFile } from "./assistant";
import { t, tn } from "../../i18n";

export const MOST = 5;
export const LARGEST = 10 * 1024 * 1024;
export const PHOTOS = "image/*";
export const DOCUMENTS = "application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif";

export interface InBox { key: number; file: File; /** Of 100, while it uploads. */ done: number; error: string; /** It was refused for what it is: sending it again is no help. */ refused?: boolean; sent: SentFile | null; /** A look at the picture from the device itself. */ look: string }

/* That the person was told once where a file goes. In this browser, for each who signs in, and
   apart for when the AI is off: a file goes nowhere then, so that says nothing of when it is on. */
const key = (person: number, off: boolean) => `vee-files-${off ? "off-" : ""}${person}`;
const here = new Set<string>();  // where the browser keeps nothing, for as long as the page is open
export const wasTold = (person: number, off = false) => { const k = key(person, off); try { return here.has(k) || localStorage.getItem(k) === "1"; } catch { return here.has(k); } };
export const told = (person: number, off = false) => { const k = key(person, off); here.add(k); try { localStorage.setItem(k, "1"); } catch { /* said again next time */ } };

class Refused extends Error {}

/** Send one file, with its progress: fetch can't tell how far an upload is. */
function upload(file: File, csrf: string, progress: (of: number) => void): [Promise<SentFile>, () => void] {
  const request = new XMLHttpRequest();
  const sent = new Promise<SentFile>((done, failed) => {
    const wrong = () => failed(new Error(t("The file didn't arrive. Check your connection and try again.")));
    request.open("POST", "/assistant/files/");
    request.setRequestHeader("X-CSRFToken", csrf);
    request.upload.onprogress = (ev) => { if (ev.lengthComputable) progress(Math.min(99, Math.round((100 * ev.loaded) / ev.total))); };
    request.onerror = wrong;
    request.ontimeout = wrong;
    request.onload = () => {
      let data: (SentFile & { error?: string }) | null = null;
      try { data = JSON.parse(request.responseText); } catch { /* not ours: a proxy's page */ }
      if (request.status === 200 && data?.id) done(data);
      else if (request.status === 413) failed(new Refused(t("That file is over 10 MB. Try a smaller one.")));
      else if (data?.error) failed(new Refused(data.error));
      else wrong();
    };
    const body = new FormData();
    body.append("file", file, file.name);
    request.send(body);
  });
  return [sent, () => request.abort()];
}

export function useFiles() {
  const { csrf } = useShared();
  const [list, setList] = useState<InBox[]>([]);
  const [full, setFull] = useState("");
  const next = useRef(1);
  const stops = useRef(new Map<number, () => void>());
  const now = useRef(list);
  now.current = list;
  const change = (at: number, patch: Partial<InBox>) => setList((old) => old.map((f) => (f.key === at ? { ...f, ...patch } : f)));
  const begin = (at: number, file: File) => {
    change(at, { done: 0, error: "" });
    const [sent, stop] = upload(file, csrf, (done) => change(at, { done }));
    stops.current.set(at, stop);
    sent.then((row) => change(at, { sent: row, done: 100 }), (e: Error) => change(at, { error: e.message, refused: e instanceof Refused }))
      .finally(() => stops.current.delete(at));
  };
  const drop = (row: InBox) => {
    stops.current.get(row.key)?.();
    if (row.look) URL.revokeObjectURL(row.look);
    // It would go by itself within a day; this is at once.
    if (row.sent) void fetch(`/assistant/files/${row.sent.id}/delete/?box=1`, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf } }).catch(() => { /* gone within a day */ });
  };
  // Leaving the page with files still in the box: they were never sent.
  useEffect(() => () => now.current.forEach(drop), []);  // eslint-disable-line react-hooks/exhaustive-deps
  return {
    list, full,
    /** Something is on its way, so the message has to wait for it. */
    under_way: list.some((f) => !f.sent && !f.error),
    ready: list.flatMap((f) => (f.sent ? [f.sent.id] : [])),
    add: (files: File[]) => {
      let room = MOST - list.filter((f) => !f.refused).length;  // a refused one goes nowhere
      let over = false;
      for (const file of files) {
        const error = file.size > LARGEST ? t("That file is over 10 MB. Try a smaller one.") : "";
        if (!error && room <= 0) { over = true; continue; }
        if (!error) room--;
        const at = next.current++;
        const look = /^image\/(jpeg|png|webp)$/.test(file.type) ? URL.createObjectURL(file) : "";
        setList((old) => [...old, { key: at, file, done: 0, error, refused: !!error, sent: null, look }]);
        if (!error) begin(at, file);
      }
      setFull(over ? tn("One message takes {n} file at most.", "One message takes {n} files at most.", MOST) : "");
    },
    again: (row: InBox) => begin(row.key, row.file),
    remove: (row: InBox) => { drop(row); setFull(""); setList((old) => old.filter((f) => f.key !== row.key)); },
    /** They went with a message: the box is empty, the files stay. */
    clear: () => { list.forEach((f) => f.look && URL.revokeObjectURL(f.look)); setFull(""); setList([]); },
  };
}
export type Files = ReturnType<typeof useFiles>;
