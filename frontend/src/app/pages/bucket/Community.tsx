/* The community's bucket lists: adventures people chose to share with everyone here, to
   search, browse and copy onto your own list. A copy is yours and private; nothing ties
   it back to the person who shared it. */
import { Pager, type PagerData } from "@/components/Pager";
import { useState } from "react";
import { length, When } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { Empty, PageHead, Prose } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { T, t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

export const wide = true;

interface Found {
  code: string; title: string; notes: string; place: string; months: number[]; season: string; days: number | null; days_max: number | null;
  done: boolean; by: string; taken: number; mine: boolean;
}
interface Props { q: string; month: number; months: string[]; found: Found[]; pager?: PagerData | null; sharing: number; urls: { list: string; new: string } }

function Shared({ a }: { a: Found }) {
  const [reporting, setReporting] = useState(false);
  return (
    <div className="card bl-card">
      <p className="bl-by small muted">{t("Shared by {name}", { name: a.by })}{a.done && <span className="bl-tag open">{t("They've done it")}</span>}</p>
      <h3>{a.title}</h3>
      <p className="bl-meta">
        {a.place && <span><Icon name="pin" />{a.place}</span>}
        {a.days && <span>{length({ days: a.days, days_max: a.days_max, year: null })}</span>}
      </p>
      <When card={a} />
      {a.notes && <Prose text={a.notes} className="prose small bl-notes" />}
      <div className="bl-actions">
        {a.mine
          ? <span className="bl-yes"><Icon name="tick" />{t("On your bucket list")}</span>
          : <PostButton to="" data={{ do: "add", code: a.code }} className="button secondary small" keepScroll><Icon name="plus" />{t("Add to my bucket list")}</PostButton>}
        {a.taken > 0 && <span className="muted small">{tn("On {n} other list", "On {n} other lists", a.taken)}</span>}
        <button type="button" className="link muted small bl-report" onClick={() => setReporting(!reporting)} aria-expanded={reporting}>{t("Report")}</button>
      </div>
      {reporting && (
        <Form className="bl-inline" keepScroll>
          <input type="hidden" name="do" value="report" />
          <input type="hidden" name="code" value={a.code} />
          <label>{t("What's wrong with it? (optional)")}<input name="reason" maxLength={300} /></label>
          <button type="submit" className="button secondary small">{t("Send report")}</button>
        </Form>
      )}
    </div>
  );
}

export default function Community({ q, month, months, found, pager, sharing, urls }: Props) {
  const searching = !!q || month > 0;
  return (
    <div className="bucket">
      <PageHead title={t("Community")} />
      <p className="lede">{t("Adventures other people here chose to share. Search for a place or a kind of trip, and add the ones you like to your own bucket list: the copy is yours to change, and private.")}</p>

      <form className="bl-search" method="get" role="search">
        <label className="bl-search-q"><span className="sr">{t("Search")}</span>
          <input type="search" name="q" defaultValue={q} placeholder={t("A place, or a kind of trip: “motorbike”, “Japan”, “on foot”")} />
        </label>
        <label><span className="sr">{t("Month")}</span>
          <select name="month" defaultValue={month || ""}>
            <option value="">{t("Any month")}</option>
            {months.map((name, i) => <option key={name} value={i + 1}>{name}</option>)}
          </select>
        </label>
        <button type="submit" className="button">{t("Search")}</button>
        {searching && <a className="link" href="?">{t("Clear")}</a>}
      </form>

      {found.length > 0
        ? <ul className="bl-grid">{found.map((a) => <li key={a.code}><Shared a={a} /></li>)}</ul>
        : <Empty>{searching ? t("Nothing shared matches that yet. Try fewer words, or another month.") : t("Nobody has shared an adventure yet. Yours could be the first.")}</Empty>}

      <Pager pager={pager} label={t("More adventures")} />

      <p className="muted small bl-foot">
        {sharing > 0
          ? <T text="You're sharing {count} of yours. To share another, or stop, edit it on <a>your bucket list</a> and change “Share with the community”." count={sharing} a={<a href={urls.list} />} />
          : <T text="To share one of yours, edit it on <a>your bucket list</a> and tick “Share with the community”. People see what you wrote and your name, never your plans." a={<a href={urls.list} />} />}
      </p>
    </div>
  );
}
