import { Finding, Findings, type FindingData } from "@/components/Finding";
import { GroupTodo, type GroupTask } from "@/components/GroupCards";
import { Handovers, type HandoverDay } from "@/components/Handovers";
import { Briefs, type Brief } from "@/components/Known";
import { useShared } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

interface Props {
  open_count: number;
  groups: { label: string; items: FindingData[] }[];
  own: FindingData[];
  closed: FindingData[];
  has_stays: boolean;
  needs_nationality: boolean;
  briefs: Brief[];
  /** Research to-dos are on for this person. */
  researched: boolean;
  not_reached?: string[];
  no_notes?: string[];
  group_tasks?: GroupTask[];
  handovers?: HandoverDay[];
}

export default function Todo({ open_count, groups, own, closed, has_stays, needs_nationality, briefs, researched, not_reached = [], no_notes = [], group_tasks = [], handovers }: Props) {
  const { site } = useShared();
  return (
    <>
      <h1>{t("To do before your trips")}</h1>
      {groups.length > 0 && <p className="lede">{tn("{n} thing to look at, most pressing first.", "{n} things to look at, most pressing first.", open_count)}</p>}
      <Handovers days={handovers} />
      <section>
        <h2 className="todo-group">{t("Your own steps")} {own.length > 0 && <small>{own.length}</small>}</h2>
        {own.length > 0 && <ul className="findings">{own.map((f) => <Finding key={f.id} f={f} />)}</ul>}
        <p><a className="button secondary small" href="/todo/new/">{t("Add a step")}</a></p>
      </section>
      {groups.map((g) => (
        <section key={g.label}>
          <h2 className="todo-group">{g.label} <small>{g.items.length}</small></h2>
          <ul className="findings">{g.items.map((f) => <Finding key={f.id} f={f} />)}</ul>
        </section>
      ))}
      <GroupTodo tasks={group_tasks} />
      {groups.length === 0 && group_tasks.length === 0 && own.length === 0 && (
        <p className="empty">
          {has_stays ? t("Nothing to do. Your upcoming trips look ready.")
            : <><T text="Nothing on your list. <a>Add an upcoming stay</a> to get started." a={<a href="/stays/new/" />} /></>}
        </p>
      )}
      {needs_nationality && (
        <p className="card"><T text="Add your nationality in <a>travel details</a> and {name} can check entry rules too." a={<a href="/todo/details/" />} name={site.name} /></p>
      )}
      <p className="muted small">
        {researched ? t("Worked out from your plan and looked up by the research agent.") : t("Worked out from your plan.")}{" "}<T text="Nothing is booked or paid for you. Always confirm visa, entry and health rules with the official source; this is not legal or medical advice. <a>Travel details</a>" a={<a href="/todo/details/" />} />
      </p>
      {not_reached.length > 0 && <p className="muted small">{t("Not researched yet: {places}. The next run goes on there.", { places: not_reached.join(", ") })}</p>}
      {no_notes.length > 0 && <p className="muted small">{t("No place notes yet for {places}. The next run goes on there.", { places: no_notes.join(", ") })}</p>}
      {briefs.length > 0 && <><h2>{t("Place briefs")}</h2><Briefs list={briefs} /></>}
      {closed.length > 0 && (
        <details className="past">
          <summary><h2>{t("Done and dismissed")}</h2></summary>
          <Findings list={closed} />
        </details>
      )}
    </>
  );
}
