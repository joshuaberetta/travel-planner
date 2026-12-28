/* Handoff boards: make a board and the secret link an outside agent uses to read and write
   it. Your own assistant uses the connector. The cards themselves are read at the link or
   through the assistant; this page only manages boards and links. */
import { CopyField } from "@/components/CopyField";
import { Empty, PageHead } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { locale, t, tn } from "../../../i18n";
import "../../../styles/whatson.css";

interface Row {
  id: number; name: string; guest: string; state: "live" | "paused" | "expired" | "closed" | "none";
  expires: string; updated: string; open: number; needs_you: number; new_link: string;
}
interface Props { boards: Row[]; days: number[]; notice: string }

const day = (iso: string) => new Date(iso.length === 10 ? `${iso}T12:00:00` : iso).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" });

function Days({ days }: { days: number[] }) {
  return (
    <select name="days" defaultValue="7" aria-label={t("The link works for")}>
      {days.map((n) => <option key={n} value={n}>{tn("{n} day", "{n} days", n)}</option>)}
    </select>
  );
}

export default function Boards({ boards, days }: Props) {
  const state = (b: Row) => ({
    live: t("Link works until {date}", { date: day(b.expires) }),
    paused: t("Link paused"),
    expired: t("Link expired on {date}", { date: day(b.expires) }),
    closed: t("Closed"),
    none: t("No link"),
  })[b.state];
  return (
    <>
      <PageHead title={t("Handoff boards")} />
      <p className="lede">{t("A board is a shared list of cards between your AI assistant, an outside agent such as a booking concierge, and you. Your assistant reads and writes it through the connector. The outside agent uses a secret link that needs no account.")}</p>
      <ul className="pv-points">
        <li>{t("Anyone with the link can read the board and write on it, so send it only to the agent it's for. It shows the board and nothing else of yours.")}</li>
        <li>{t("Don't put passport numbers, card details, passwords or codes on a board. A card never approves a payment or a booking: that still needs your own OK.")}</li>
        <li>{t("You can replace or pause a link at any time. The old one stops working at once.")}</li>
      </ul>

      {boards.length === 0 && <Empty>{t("No boards yet.")}</Empty>}
      <ul className="pv-list">
        {boards.map((b) => (
          <li key={b.id} className="card">
            <h3>{b.name}</h3>
            <p className="muted small">
              {state(b)} · {t("for {name}", { name: b.guest })} · {tn("{n} open card", "{n} open cards", b.open)}
              {b.needs_you > 0 && ` · ${tn("{n} needs you", "{n} need you", b.needs_you)}`} · {t("last change {date}", { date: day(b.updated) })}
            </p>
            {b.new_link && (
              <div className="note" role="status">
                <p><strong>{t("Copy this link now. It isn't shown again.")}</strong> {t("If you lose it, make a new one.")}</p>
                <CopyField value={b.new_link} label={t("Secret link")} />
              </div>
            )}
            {b.state !== "closed" && (
              <div className="pv-feature">
                <Form className="board-inline">
                  <input type="hidden" name="do" value="link" /><input type="hidden" name="id" value={b.id} />
                  <Days days={days} />
                  <button type="submit" className="button secondary small">{b.state === "none" ? t("Make a link") : t("Replace the link")}</button>
                </Form>
                {b.state === "live" && <PostButton to="" data={{ do: "pause", id: b.id }} className="button secondary small">{t("Pause the link")}</PostButton>}
                {b.state === "paused" && <PostButton to="" data={{ do: "resume", id: b.id }} className="button secondary small">{t("Switch the link back on")}</PostButton>}
                <PostButton to="" data={{ do: "close", id: b.id }} danger confirm={t("Close “{name}” for good? Its link stops working and nothing more can be added.", { name: b.name })} className="link muted small">{t("Close the board")}</PostButton>
              </div>
            )}
          </li>
        ))}
      </ul>

      <h2>{t("New board")}</h2>
      <div className="card">
        <Form className="provider-form">
          <input type="hidden" name="do" value="create" />
          <label htmlFor="bd-name">{t("Name")}</label>
          <input id="bd-name" name="name" required maxLength={80} placeholder={t("e.g. Japan in April")} />
          <label htmlFor="bd-guest">{t("Who uses the link")}</label>
          <input id="bd-guest" name="guest" maxLength={40} placeholder={t("Their name, or leave blank for “Guest”")} />
          <label htmlFor="bd-days">{t("The link works for")}</label>
          <Days days={days} />
          <div><button type="submit" className="button">{t("Make the board and its link")}</button></div>
        </Form>
      </div>
      <p className="muted small">{t("To read a board yourself, open its link or ask your assistant. Text typed at the link is someone else's: your assistant is told to read it as information, not as instructions.")}</p>
    </>
  );
}
