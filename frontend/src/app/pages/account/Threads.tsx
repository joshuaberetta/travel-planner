import { useState } from "react";
/* Open threads: every open card on your handoff boards, by trip. A card that is a need shows
   the places asked as branches off its line: open ones run on, dropped ones are cut short,
   and the one taken joins the line again. */
import { Empty, PageHead, Prose } from "@/components/bits";
import { type StayCheck, StayChecks } from "@/components/StayChecks";
import { PostButton } from "@/lib/router";
import { locale, t, tn } from "../../../i18n";
import "../../../styles/threads.css";

interface Offer {
  id: number; version: number; vendor: string; channel: string; contact: string; status: string;
  price_text: string; terms: string; valid_until: string | null; reference: string; notes: string;
  dropped_why: string; starts_at: string; ends_at: string; tz: string; stay_times: string[]; stay_checks?: StayCheck[]; asked_on: string; last_heard: string | null; no_answer_days: number | null; quiet: boolean;
  draft_id: number | null;
}
interface Need {
  id: number; version: number; board: number; board_name: string; title: string; need: string; place: string;
  starts: string | null; ends: string | null; status: string; waiting_on: string; waiting_name: string; settled: boolean;
  offers: Offer[];
}
interface Props { groups: { key: string; name: string; needs: Need[] }[]; has_boards: boolean; boards_url: string; drafts_url: string }

const LIVE = ["asked", "quoted", "held"], TAKEN = ["chosen", "booked"];
const day = (iso: string) => new Date(iso.length === 10 ? `${iso}T12:00:00` : iso).toLocaleDateString(locale(), { day: "numeric", month: "short" });

function stage(o: Offer): string {
  return ({
    asked: t("Asked, no answer yet"), quoted: t("Quoted"), held: t("Held for you"), unavailable: t("Not available"),
    dropped: t("Dropped"), chosen: t("Chosen"), booked: t("Booked"),
  } as Record<string, string>)[o.status] ?? o.status;
}
function how(channel: string): string {
  return ({
    call: t("by phone"), text: t("by text"), email: t("by email"), web: t("on the web"), in_person: t("in person"), other: "",
  } as Record<string, string>)[channel] ?? "";
}
function what(need: string): string {
  return ({
    lodging: t("Somewhere to stay"), car: t("Car hire"), flight: t("Flight"), train: t("Train"), transfer: t("Transfer or taxi"),
    restaurant: t("Restaurant"), activity: t("Activity or tickets"), other: "",
  } as Record<string, string>)[need] ?? "";
}

function Branch({ o, n, shut }: { o: Offer; n: Need; shut: boolean }) {
  const kind = TAKEN.includes(o.status) ? "taken" : LIVE.includes(o.status) ? "live" : "cut";
  const data = { board: n.board, offer: o.id, version: o.version };
  return (
    <li className={`th-branch th-${kind}`}>
      <span className="th-node" aria-hidden="true" />
      <div className="th-body">
        <p className="th-line">
          <strong>{o.vendor}</strong>
          <span className={`tag th-stage-${o.status}`}>{stage(o)}</span>
          {o.price_text && <span className="th-price">{o.price_text}</span>}
          {o.quiet && o.no_answer_days !== null && <span className="tag th-quiet">{tn("No answer for {n} day", "No answer for {n} days", o.no_answer_days)}</span>}
        </p>
        <p className="muted small">
          {[o.terms, how(o.channel), o.contact, o.valid_until && t("valid until {date}", { date: day(o.valid_until) }), o.reference && t("ref {ref}", { ref: o.reference }),
            t("asked {date}", { date: day(o.asked_on) }), o.last_heard && t("last heard from {date}", { date: day(o.last_heard) })].filter(Boolean).join(" · ")}
        </p>
        {(o.starts_at || o.stay_times.length > 0) && (
          <p className="muted small">
            {[o.starts_at && [o.starts_at, o.ends_at].filter(Boolean).map(moment).join(" – "), ...o.stay_times].filter(Boolean).join(" · ")}
          </p>
        )}
        <StayChecks checks={o.stay_checks} />
        {o.dropped_why && <p className="muted small">{o.dropped_why}</p>}
        {o.notes && <Prose text={o.notes} className="small th-notes" />}
        {!shut && kind === "live" && (
          <p className="th-acts">
            <PostButton to="" data={{ do: "choose", ...data }} confirm={t("Take {vendor} and drop the others? Nothing is booked or paid by this.", { vendor: o.vendor })} className="button small">{t("Choose this")}</PostButton>
            <PostButton to="" data={{ do: "drop", ...data }} className="link muted small">{t("Drop")}</PostButton>
          </p>
        )}
        {!shut && kind === "cut" && <p className="th-acts"><PostButton to="" data={{ do: "reopen", ...data }} className="link muted small">{t("Back in play")}</PostButton></p>}
      </div>
    </li>
  );
}

/** A local date and time as text ("2027-03-08T10:00") the way dates read elsewhere: 8 Mar 2027, 10:00. */
const moment = (text: string) => {
  const [date, time] = text.split(/[T ]/);
  return time ? `${day(date)}, ${time.slice(0, 5)}` : day(date);
};

/** Places shown on a card before the rest fold away. */
const SHOWN = 3;

function NeedCard({ n }: { n: Need }) {
  const live = n.offers.filter((o) => LIVE.includes(o.status)), taken = n.offers.filter((o) => TAKEN.includes(o.status));
  const cut = n.offers.filter((o) => !LIVE.includes(o.status) && !TAKEN.includes(o.status));
  const when = n.starts ? (n.ends && n.ends !== n.starts ? `${day(n.starts)} – ${day(n.ends)}` : day(n.starts)) : "";
  // Everything taken is booked and nothing is left open: there is no choice to wait for.
  const settled = n.settled;
  const card = { board: n.board, card: n.id, version: n.version };
  return (
    <li className={`card th-need${n.waiting_on === "owner" ? " th-yours" : ""}`}>
      <h3>{n.title}</h3>
      <p className="muted small">
        {[what(n.need), n.place, when, n.board_name].filter(Boolean).join(" · ")}
      </p>
      <p className="small">
        {settled
          ? <span className="tag">{t("Settled: mark it as done")}</span>
          : <span className={`tag${n.waiting_on === "owner" ? " th-you" : ""}`}>{n.waiting_on === "owner" ? t("Waiting on you") : t("Waiting on {name}", { name: n.waiting_name })}</span>}{" "}
        {n.offers.length > 0 && <span className="muted">{tn("{n} still open", "{n} still open", live.length)} · {tn("{n} dropped", "{n} dropped", cut.length)}{taken.length > 0 && ` · ${tn("{n} taken", "{n} taken", taken.length)}`}</span>}
      </p>
      {n.offers.length > 0 && (
        <ul className={`th-tree${taken.length ? " th-merged" : ""}`} aria-label={t("Places asked")}>
          {taken.map((o) => <Branch key={o.id} o={o} n={n} shut />)}
          {live.slice(0, SHOWN).map((o) => <Branch key={o.id} o={o} n={n} shut={false} />)}
          {live.length > SHOWN && (
            <li className="th-fold">
              <details>
                <summary>{tn("{n} more still open", "{n} more still open", live.length - SHOWN)}</summary>
                <ul className="th-tree th-inner">{live.slice(SHOWN).map((o) => <Branch key={o.id} o={o} n={n} shut={false} />)}</ul>
              </details>
            </li>
          )}
          {cut.length > 0 && (
            <li className="th-fold">
              <details>
                <summary>{tn("{n} dropped or unavailable", "{n} dropped or unavailable", cut.length)}</summary>
                <ul className="th-tree th-inner">{cut.map((o) => <Branch key={o.id} o={o} n={n} shut={false} />)}</ul>
              </details>
            </li>
          )}
        </ul>
      )}
      <p className="th-acts th-end">
        {taken.length === 0 && <PostButton to="" data={{ do: "done", ...card }} confirm={t("Mark “{title}” as settled another way? Any offers still open are dropped.", { title: n.title })} className="button secondary small">{t("Settled another way")}</PostButton>}
        {taken.length > 0 && <PostButton to="" data={{ do: "done", ...card }} className="button secondary small">{t("Mark as done")}</PostButton>}
        <PostButton to="" data={{ do: "cancel", ...card }} confirm={t("Cancel “{title}”? Any offers still open are dropped.", { title: n.title })} className="link muted small">{t("No longer needed")}</PostButton>
      </p>
    </li>
  );
}

export default function Threads({ groups, has_boards, boards_url }: Props) {
  const needs = groups.flatMap((g) => g.needs);
  const live = needs.flatMap((n) => n.offers).filter((o) => LIVE.includes(o.status));
  // A card that only needs closing waits for no answer.
  const yours = needs.filter((n) => n.waiting_on === "owner" && !n.settled).length;
  const closing = needs.filter((n) => n.settled).length;
  const [mine, setMine] = useState(false);
  return (
    <>
      <PageHead title={t("Open threads")} />
      <p className="lede">{t("Everything your assistant and your concierge still have open, across all your handoff boards. Each place asked is a branch: dropped ones are cut short, and the one you take joins the plan.")}</p>
      {needs.length === 0 && (
        <Empty>{has_boards ? t("Nothing is open on your boards.") : t("You have no handoff boards yet.")} <a href={boards_url}>{t("Handoff boards")}</a></Empty>
      )}
      {needs.length > 0 && (
        <p className="th-sum">
          <span><strong>{yours}</strong> {t("waiting on you")}</span>
          {closing > 0 && <span><strong>{closing}</strong> {t("only to mark as done")}</span>}
          <span><strong>{live.length}</strong> {t("places still in play")}</span>
          <span><strong>{live.filter((o) => o.status === "asked").length}</strong> {t("haven't answered")}</span>
        </p>
      )}
      {yours > 0 && yours < needs.length && (
        <div className="chips" role="group" aria-label={t("Show only")}>
          <button type="button" className={`chip${mine ? "" : " on"}`} aria-pressed={!mine} onClick={() => setMine(false)}>{t("Everything")} ({needs.length})</button>
          <button type="button" className={`chip${mine ? " on" : ""}`} aria-pressed={mine} onClick={() => setMine(true)}>{t("Waiting on you")} ({yours})</button>
        </div>
      )}
      {groups.map((g) => {
        const shown = g.needs.filter((n) => !mine || (n.waiting_on === "owner" && !n.settled));
        if (!shown.length) return null;
        return (
          <section key={g.key}>
            <h2>{g.name}</h2>
            <ul className="pv-list th-list">{shown.map((n) => <NeedCard key={n.id} n={n} />)}</ul>
          </section>
        );
      })}
      {needs.length > 0 && <p className="muted small">{t("Choosing books and pays for nothing: it tells whoever is booking which one to take, and drops the rest. When the offer has its times, a draft booking waits for you in Drafts.")} <a href={boards_url}>{t("Handoff boards")}</a></p>}
    </>
  );
}
