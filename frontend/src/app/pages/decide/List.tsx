import { Empty, PageHead } from "@/components/bits";
import { type DecisionHead, type Priority, WEIGHT_WORDS } from "@/components/DecideTypes";
import { Icon } from "@/components/Icon";
import { PostButton } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

type Card = DecisionHead & { options: string[]; aside: number; chosen: string | null };
interface Shared { title: string; by: string; dates: string; status_label: string; url: string }
interface Props { open: Card[]; decided: Card[]; dropped: Card[]; priorities: Priority[]; shared?: Shared[] }

function Cards({ list }: { list: Card[] }) {
  return (
    <ul className="dcards">
      {list.map((d) => (
        <li key={d.code} className={`card dcard is-${d.status}`}>
          <a className="dcard-main" href={d.url}>
            <span className="dswitch-kicker">{d.status_label} · {d.dates}</span>
            <strong>{d.title}</strong>
            {d.chosen ? <span><T text="Chose <b>{chosen}</b>" b={<b />} chosen={d.chosen} /></span>
              : d.options.length ? <span className="dcard-options">{d.options.map((o) => <span key={o} className="tag">{o}</span>)}</span>
                : <span className="muted">{t("No options yet")}</span>}
            {d.aside > 0 && <span className="muted small">{tn("{n} option set aside", "{n} options set aside", d.aside)}</span>}
          </a>
          {d.status === "dropped" && <PostButton to={`${d.url}do/pick-up/`} className="button secondary small">{t("Pick up again")}</PostButton>}
        </li>
      ))}
    </ul>
  );
}

export default function DecideList({ open, decided, dropped, priorities, shared = [] }: Props) {
  const none = !open.length && !decided.length && !dropped.length;
  return (
    <div className="decide">
      <PageHead title={t("Decide")}>
        <a className="button" href="/decide/new/"><Icon name="plus" />{" "}{t("Something to decide")}</a>
      </PageHead>
      <p className="lede">{t("For a stretch you haven't settled: keep a few options side by side, see what each would mean, and choose when you're ready. Options stay yours alone unless you ask someone to compare them with you.")}</p>
      {shared.length > 0 && (
        <section aria-labelledby="asked">
          <h2 id="asked">{t("You've been asked")}</h2>
          <ul className="dcards">
            {shared.map((d) => (
              <li key={d.url} className="card dcard">
                <a className="dcard-main" href={d.url}>
                  <span className="dswitch-kicker">{d.status_label} · {d.dates}</span>
                  <strong>{d.title}</strong>
                  <span className="muted">{t("{name} is deciding, and asked what you think.", { name: d.by })}</span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
      {none ? (
        <Empty>
          <p><strong>{t("Nothing undecided.")}</strong></p>
          <p className="muted">{t("“June and July: Italy, Spain or Colombia?” Start with the dates that are open, then add the places you're weighing.")}</p>
          <p className="row-actions"><a className="button" href="/decide/new/">{t("Start one")}</a> <a className="button secondary" href="/ideas/">{t("Not sure where? Get suggestions")}</a></p>
        </Empty>
      ) : (
        <>
          {open.length > 0 && <Cards list={open} />}
          {decided.length > 0 && <><h2>{t("Decided")}</h2><Cards list={decided} /></>}
          {dropped.length > 0 && <details className="past"><summary><h2>{t("Dropped")}</h2></summary><Cards list={dropped} /></details>}
        </>
      )}
      <section className="card matters-brief">
        <h2>{t("What matters to you")}</h2>
        {priorities.length ? (
          <ul className="matters-tags">{priorities.map((p) => <li key={p.id}><strong>{p.label}</strong> <span className="muted">{t(WEIGHT_WORDS[p.weight])}</span></li>)}</ul>
        ) : <p className="muted">{t("Nothing yet. Say what you look for in a place, and each new decision starts from that list.")}</p>}
        <p><a href="/todo/details/#matters">{t("Change the list")}</a> <span className="muted small">{t("Each decision gets its own copy to adjust.")}</span></p>
      </section>
    </div>
  );
}
