/* Files in the conversation with Vee: in the box before they are sent, and the
   card under the answer where the person says where each one goes. Nothing is
   saved before they tap it. */
import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import { PdfLink, Receipt } from "./Receipt";
import { ask } from "../lib/ask";
import type { Assistant, Entry, Offer, SentFile } from "@/lib/assistant";
import type { Files } from "@/lib/chatfiles";
import "../../styles/chatfiles.css";
import { t } from "../../i18n";

/** What is attached and not sent yet: a small look at each, how far it is, and a cross. */
export function FilesInBox({ files }: { files: Files }) {
  const list = useRef<HTMLUListElement>(null);
  const seen = useRef(new Set<number>());
  // The list scrolls by itself: what went wrong comes into view in it.
  useEffect(() => {
    const wrong = files.list.filter((f) => f.error);
    const fresh = wrong.find((f) => !seen.current.has(f.key));
    seen.current = new Set(wrong.map((f) => f.key));
    const box = list.current;
    const row = fresh && box?.querySelector(`[data-file="${fresh.key}"]`);
    if (!box || !row) return;
    const [out, at] = [box.getBoundingClientRect(), row.getBoundingClientRect()];
    if (at.top < out.top) box.scrollTop += at.top - out.top;
    else if (at.bottom > out.bottom) box.scrollTop += at.bottom - out.bottom;
  }, [files.list]);
  if (!files.list.length && !files.full) return null;
  return (
    <div className="chat-files">
      <ul ref={list}>
        {files.list.map((f) => (
          <li key={f.key} data-file={f.key} className={f.error ? "failed" : undefined}>
            {f.look ? <img src={f.look} alt="" /> : <Icon name="page" />}
            <span className="chat-file-name">
              <bdi>{f.file.name}</bdi>
              {f.error
                ? <small role="alert">{f.error} {!f.refused && <button type="button" className="link" onClick={() => files.again(f)}>{t("Try again")}</button>}</small>
                : !f.sent && <progress max={100} value={f.done} aria-label={t("Uploading {name}", { name: f.file.name })} />}
            </span>
            <button type="button" className="chat-file-off" aria-label={t("Remove {label}", { label: f.file.name })} onClick={() => files.remove(f)}><Icon name="close" /></button>
          </li>
        ))}
      </ul>
      {files.full && <p className="small" role="status">{files.full}</p>}
    </div>
  );
}

/** What was sent, in the message it was sent with. */
export function FilesSent({ files }: { files: SentFile[] }) {
  return (
    <ul className="chat-sent">
      {files.map((f) => (
        <li key={f.id}>
          {f.there && f.url ? (f.pdf ? <PdfLink file={{ ...f, url: f.url, document: true }} /> : <Receipt file={{ ...f, url: f.url, document: true }} alt={f.name} look="small" />)
            : <span className="chat-file-gone"><Icon name="page" /></span>}
          {!(f.there && f.pdf) && <bdi>{f.name}</bdi>}
        </li>
      ))}
    </ul>
  );
}

const line = (e: Entry) => <span><strong><bdi>{e.label}</bdi></strong><small>{e.kind === "booking" ? t("Booking") : t("Expense")} · {e.when}</small></span>;

/** One of their own expenses or bookings, chosen by hand. */
function Picker({ assistant, busy, choose, close }: { assistant: Assistant; busy: boolean; choose: (e: Entry) => void; close: () => void }) {
  const [words, setWords] = useState("");
  const [found, setFound] = useState<Entry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  const { entries } = assistant;
  useEffect(() => { box.current?.focus({ preventScroll: true }); }, []);
  useEffect(() => {
    let old = false;
    const timer = setTimeout(() => {
      entries(words).then((list) => { if (!old) { setFound(list); setFailed(false); } }, () => { if (!old) setFailed(true); });
    }, words ? 250 : 0);
    return () => { old = true; clearTimeout(timer); };
  }, [words, entries]);
  return (
    <div className="file-picker" onKeyDown={(ev) => { if (ev.key === "Escape") { ev.stopPropagation(); close(); } }}>
      <label>{t("Find an expense or a booking")}<input ref={box} type="search" value={words} onChange={(ev) => setWords(ev.target.value)} /></label>
      {failed && <p className="chat-error small" role="alert">{t("That didn't work. Try again in a moment.")}</p>}
      {found && found.length === 0 && <p className="muted small" role="status">{t("Nothing found.")}</p>}
      {found && found.length > 0 && (
        <ul>{found.map((e) => <li key={e.to}><button type="button" disabled={busy} onClick={() => choose(e)}><Icon name={e.kind === "booking" ? "ticket" : "wallet"} />{line(e)}</button></li>)}</ul>
      )}
      <button type="button" className="link" onClick={close}>{t("Cancel")}</button>
    </div>
  );
}

/** What the file says differently from what is saved. Nothing of it is taken over unasked. */
function Differs({ entry, busy, put }: { entry: Entry; busy: boolean; put: (update: boolean) => void }) {
  return (
    <div className="file-differs">
      <p>{t("The file says something else than what you saved:")}</p>
      <dl>
        {(entry.differs ?? []).map((d) => (
          <div key={d.what}><dt>{d.what}</dt><dd>{t("Saved")}: <bdi>{d.saved || t("nothing")}</bdi></dd><dd>{t("In the file")}: <bdi>{d.file}</bdi></dd></div>
        ))}
      </dl>
      <div className="file-acts">
        <button type="button" className="button small" disabled={busy} onClick={() => put(false)}>{t("Attach, keep what I saved")}</button>
        <button type="button" className="button secondary small" disabled={busy} onClick={() => put(true)}>{t("Attach and take over the file's details")}</button>
      </div>
    </div>
  );
}

function OneOffer({ assistant, file, offer }: { assistant: Assistant; file: SentFile; offer: Offer }) {
  const { busy, putFile } = assistant;
  const [none, setNone] = useState(false);  // "None of these"
  const [chosen, setChosen] = useState<Entry | null>(null);
  const [picking, setPicking] = useState(false);
  const options = none ? [] : offer.options ?? [];
  const put = (to: string, update = false) => { void putFile(file.id, { to, offer: offer.n, update }); };
  const take = (e: Entry) => { if (e.differs?.length) setChosen(e); else put(e.to); };
  const only = options.length === 1 ? options[0] : chosen;
  const expense = offer.for === "expense";
  return (
    <div className="file-offer">
      <p className="file-what"><strong><bdi>{offer.title}</bdi></strong>{(offer.details ?? []).map((d) => <span key={d}><bdi>{d}</bdi></span>)}</p>
      {(offer.look ?? []).length > 0 && <p className="small">{t("Please check:")} {offer.look!.join(" ")}</p>}
      {(offer.already ?? []).length > 0 && <p className="small file-already">{t("You may have entered this already:")} {offer.already!.join("; ")}</p>}
      {picking ? <Picker assistant={assistant} busy={busy} choose={(e) => put(e.to)} close={() => setPicking(false)} /> : (
        <>
          {only ? (
            <>
              <p className="file-entry"><Icon name={only.kind === "booking" ? "ticket" : "wallet"} /><a href={only.url}>{line(only)}</a></p>
              {only.differs?.length ? <Differs entry={only} busy={busy} put={(update) => put(only.to, update)} />
                : <div className="file-acts"><button type="button" className="button small" disabled={busy} onClick={() => put(only.to)}>{t("Yes, attach it there")}</button></div>}
            </>
          ) : options.length > 1 ? (
            <ul className="file-options">
              {options.map((e) => <li key={e.to}><button type="button" disabled={busy} onClick={() => take(e)}><Icon name={e.kind === "booking" ? "ticket" : "wallet"} />{line(e)}</button></li>)}
              <li><button type="button" disabled={busy} onClick={() => setNone(true)}>{t("None of these")}</button></li>
            </ul>
          ) : (
            <div className="file-acts">
              {offer.can_add && <button type="button" className="button small" disabled={busy} onClick={() => put("new")}>{expense ? t("Yes, add the expense") : t("Yes, add the booking")}</button>}
              <a className={`button small${offer.can_add ? " secondary" : ""}`} href={offer.form}>{offer.can_add ? t("Change it first") : t("Fill in the rest")}</a>
            </div>
          )}
          <p className="file-more">
            {only && !none && <button type="button" className="link" disabled={busy} onClick={() => { setChosen(null); setNone(true); }}>{expense ? t("No, it's a new expense") : t("No, it's a new booking")}</button>}
            <button type="button" className="link" disabled={busy} onClick={() => setPicking(true)}>{t("Choose another entry")}</button>
          </p>
        </>
      )}
    </div>
  );
}

/** Where one file goes. */
export function FileCard({ assistant, file, several }: { assistant: Assistant; file: SentFile; several: boolean }) {
  const { busy, putFile, dropFile } = assistant;
  const [picking, setPicking] = useState(false);
  const open = file.offers.filter((o) => o.done === undefined || (o.done === null && o.for));
  const done = file.offers.filter((o) => !open.includes(o));
  const remove = async () => {
    if (await ask(t("Delete this file? What you already attached keeps its own copy."), t("Delete"), true)) await dropFile(file.id);
  };
  return (
    <section className="file-card" aria-label={file.name}>
      {several && <p className="small muted"><bdi>{file.name}</bdi></p>}
      {done.map((o) => o.done && o.removed
        ? <div key={o.n} className="file-removed"><p className="muted small">{o.done.kind === "booking" ? t("The file was removed from this booking:") : t("The file was removed from this expense:")}</p><p className="file-entry"><Icon name={o.done.kind === "booking" ? "ticket" : "wallet"} /><a href={o.done.url}>{line(o.done)}</a></p></div>
        : o.done
        ? <p key={o.n} className="file-entry done"><Icon name="tick" /><a href={o.done.url}>{line(o.done)}</a></p>
        : <p key={o.n} className="muted small">{t("The entry it was attached to is gone, and the file with it.")}</p>)}
      {open.map((o) => <OneOffer key={o.n} assistant={assistant} file={file} offer={o} />)}
      {file.there && file.offers.length === 0 && (picking
        ? <Picker assistant={assistant} busy={busy} choose={(e) => { void putFile(file.id, { to: e.to }); }} close={() => setPicking(false)} />
        : (
          <div className="file-acts">
            <button type="button" className="button small" disabled={busy} onClick={() => setPicking(true)}>{t("Choose an entry")}</button>
            <a className="button secondary small" href={`/money/new/?file=${file.id}`}>{t("New expense")}</a>
            <a className="button secondary small" href={`/bookings/new/?file=${file.id}`}>{t("New booking")}</a>
          </div>
        ))}
      {file.there && <p className="muted small">{t("Not attached anywhere, the file is deleted within 24 hours.")} <button type="button" className="link" disabled={busy} onClick={() => { void remove(); }}>{t("Delete it now")}</button></p>}
      {!file.there && done.length === 0 && <p className="muted small">{t("This file is deleted.")}</p>}
    </section>
  );
}

/** On a form: the file that goes on the entry when it is saved. */
export function WithFile({ file }: { file?: { url: string; name: string; pdf: boolean; width?: number; height?: number } | null }) {
  if (!file) return null;
  return (
    <div className="with-file">
      {file.pdf ? <PdfLink file={{ ...file, document: true }} /> : <Receipt file={{ ...file, document: true }} alt={file.name} look="side" />}
      <p className="small">{t("This file is attached when you save.")}</p>
    </div>
  );
}
