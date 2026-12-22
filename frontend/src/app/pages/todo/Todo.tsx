import { Finding, Findings, type FindingData } from "@/components/Finding";
import { GroupTodo, type GroupTask } from "@/components/GroupCards";
import { Briefs, type Brief } from "@/components/Known";
import { plural } from "@/components/bits";
import { useShared } from "@/lib/router";

interface Props {
  open_count: number;
  groups: { label: string; items: FindingData[] }[];
  closed: FindingData[];
  has_stays: boolean;
  needs_nationality: boolean;
  briefs: Brief[];
  agent_on: boolean;
  group_tasks?: GroupTask[];
}

export default function Todo({ open_count, groups, closed, has_stays, needs_nationality, briefs, agent_on, group_tasks = [] }: Props) {
  const { site } = useShared();
  return (
    <>
      <h1>To do before your trips</h1>
      {groups.length > 0 && <p className="lede">{plural(open_count, "thing")} to look at, most pressing first.</p>}
      {groups.map((g) => (
        <section key={g.label}>
          <h2 className="todo-group">{g.label} <small>{g.items.length}</small></h2>
          <ul className="findings">{g.items.map((f) => <Finding key={f.id} f={f} />)}</ul>
        </section>
      ))}
      <GroupTodo tasks={group_tasks} />
      {groups.length === 0 && group_tasks.length === 0 && (
        <p className="empty">
          {has_stays ? "Nothing to do. Your upcoming trips look ready."
            : <>Nothing on your list. <a href="/stays/new/">Add an upcoming stay</a> to get started.</>}
        </p>
      )}
      {needs_nationality && (
        <p className="card">Add your nationality in <a href="/todo/details/">travel details</a> and {site.name} can check entry rules too.</p>
      )}
      <p className="muted small">
        Worked out from your plan{agent_on && " and looked up by the research agent"}. Nothing is booked or paid for you.
        Always confirm visa, entry and health rules with the official source; this is not legal or medical advice.{" "}
        <a href="/todo/details/">Travel details</a>
      </p>
      {briefs.length > 0 && <><h2>Place briefs</h2><Briefs list={briefs} /></>}
      {closed.length > 0 && (
        <details className="past">
          <summary><h2>Done and dismissed</h2></summary>
          <Findings list={closed} />
        </details>
      )}
    </>
  );
}
