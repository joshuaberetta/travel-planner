/* The Tasks and Ideas tabs of a group trip. */
import { Field, Fields, FormErrors, PlacePicker, type DjangoForm } from "./Form";
import { type Author, Avatar, Fold, type Me, Section, useFormReset } from "./GroupBits";
import { Icon } from "./Icon";
import { Prose, plural } from "./bits";
import { Form, PostButton } from "../lib/router";

export interface Task {
  id: number; title: string; notes: string; assignee: Author | null; mine: boolean; due: string; overdue: boolean;
  done: boolean; done_by: string; edit_url: string | null;
}
export interface Idea {
  id: number; title: string; notes: string; place: string; status: "open" | "accepted" | "dropped"; status_label: string;
  votes: number; voted: boolean; by: string; can_vote: boolean; can_accept: boolean; can_drop: boolean; can_reopen: boolean;
}

const wrong = (form: DjangoForm) => form.errors.length > 0 || Object.values(form.fields).some((f) => f.errors.length > 0);

function TaskRow({ t, me, to }: { t: Task; me: Me; to: string }) {
  return (
    <li className={`g-task${t.done ? " done" : ""}${t.mine && !t.done ? " mine" : ""}`}>
      {me.can_post ? (
        <PostButton to={to} data={{ do: "task_done", id: t.id, done: t.done ? 0 : 1 }} className="g-check"
          role="checkbox" aria-checked={t.done} aria-label={`${t.done ? "Not done after all" : "Done"}: ${t.title}`}>
          {t.done && <Icon name="tick" />}
        </PostButton>
      ) : <span className="g-check still" aria-hidden="true">{t.done && <Icon name="tick" />}</span>}
      <div className="g-task-main">
        <div className="g-task-title">{t.title}</div>
        <Prose text={t.notes} links className="small muted" />
        <div className="small muted g-task-meta">
          {t.done ? (t.done_by ? `Done by ${t.done_by}` : "Done")
            : <>
              {t.assignee ? (t.mine ? "Yours" : t.assignee.name) : "Anyone"}
              {t.due && <> · <span className={t.overdue ? "hot" : undefined}>{t.overdue ? "was due" : "by"} {t.due}</span></>}
            </>}
        </div>
      </div>
      {t.assignee && !t.done && <Avatar who={t.assignee} small />}
      {t.edit_url && <a className="g-tool" href={t.edit_url} aria-label={`Edit: ${t.title}`}><Icon name="edit" /></a>}
    </li>
  );
}

export function GroupTasks({ tasks, me, to, form }: { tasks: Task[]; me: Me; to: string; form: DjangoForm | null }) {
  const open = tasks.filter((t) => !t.done);
  const done = tasks.filter((t) => t.done);
  return (
    <Section title="Tasks" count={open.length || undefined}>
      {form && <AddTask form={form} to={to} first={tasks.length === 0} />}
      {tasks.length === 0 && !form && <p className="empty">No tasks yet.</p>}
      {open.length > 0 && <ul className="g-tasks card">{open.map((t) => <TaskRow key={t.id} t={t} me={me} to={to} />)}</ul>}
      {open.length === 0 && tasks.length > 0 && <p className="empty">Everything is done.</p>}
      {done.length > 0 && (
        <details className="g-done">
          <summary>{plural(done.length, "task")} done</summary>
          <ul className="g-tasks card">{done.map((t) => <TaskRow key={t.id} t={t} me={me} to={to} />)}</ul>
        </details>
      )}
      <p className="muted small">A task given to you also shows on your own <a href="/todo/">To do</a> page. Passport and visa checks stay on each person's own list.</p>
    </Section>
  );
}

function AddTask({ form, to, first }: { form: DjangoForm; to: string; first: boolean }) {
  const reset = useFormReset(form);
  return (
    <Fold label="Add a task" open={first || wrong(form)}>
      <Form action={to} keepScroll className="form" {...reset}>
        <input type="hidden" name="do" value="task_add" />
        <FormErrors form={form} />
        <Field field={form.fields.title} />
        <Fields form={form} names={["assignee", "due"]} />
        <div className="form-actions"><button type="submit" className="button">Add task</button></div>
      </Form>
    </Fold>
  );
}

export function GroupIdeas({ ideas, me, to, form }: { ideas: Idea[]; me: Me; to: string; form: DjangoForm | null }) {
  const open = ideas.filter((i) => i.status === "open");
  const decided = ideas.filter((i) => i.status !== "open");
  return (
    <Section title="Ideas" count={open.length || undefined}>
      {form && <AddIdea form={form} to={to} first={ideas.length === 0} />}
      {open.length === 0 && <p className="empty">{ideas.length ? "No open ideas." : "No ideas yet. Suggest a place or something to do, and see who's in."}</p>}
      <ul className="g-ideas">
        {open.map((i) => <IdeaCard key={i.id} i={i} to={to} />)}
      </ul>
      {decided.length > 0 && (
        <details className="g-done">
          <summary>{plural(decided.length, "idea")} decided</summary>
          <ul className="g-ideas">{decided.map((i) => <IdeaCard key={i.id} i={i} to={to} />)}</ul>
        </details>
      )}
      {me.can_manage && open.some((i) => !i.place) && (
        <p className="muted small">An idea with a place can go straight onto the route. For the others, add the stop or task by hand.</p>
      )}
    </Section>
  );
}

function IdeaCard({ i, to }: { i: Idea; to: string }) {
  return (
    <li className={`card g-idea is-${i.status}`}>
      {i.can_vote ? (
        <PostButton to={to} data={{ do: "idea_vote", id: i.id, on: i.voted ? 0 : 1 }} className={`g-vote${i.voted ? " on" : ""}`}
          aria-pressed={i.voted} aria-label={`${i.voted ? "Take back your vote for" : "Vote for"} ${i.title}. ${plural(i.votes, "vote")}`}>
          <Icon name="chevron" className="up" /><b>{i.votes}</b>
        </PostButton>
      ) : <span className="g-vote still" aria-label={plural(i.votes, "vote")}><b>{i.votes}</b></span>}
      <div className="g-idea-main">
        <h3>{i.title}</h3>
        {i.place && <div className="small"><Icon name="pin" className="inline" /> {i.place}</div>}
        <Prose text={i.notes} links className="small" />
        <div className="small muted">
          {i.by && <>Suggested by {i.by}</>}
          {i.status !== "open" && <> · <span className={`pill ${i.status === "accepted" ? "new" : "possible"}`}>{i.status_label}</span></>}
        </div>
        {(i.can_accept || i.can_drop || i.can_reopen) && (
          <div className="g-idea-actions">
            {i.can_accept && <PostButton to={to} data={{ do: "idea_accept", id: i.id }} className="button small">Add to the route</PostButton>}
            {i.can_drop && <PostButton to={to} data={{ do: "idea_drop", id: i.id }} className="link muted" confirm={`Drop “${i.title}”?`}>Drop</PostButton>}
            {i.can_reopen && <PostButton to={to} data={{ do: "idea_reopen", id: i.id }} className="link">Open again</PostButton>}
          </div>
        )}
      </div>
    </li>
  );
}

function AddIdea({ form, to, first }: { form: DjangoForm; to: string; first: boolean }) {
  const reset = useFormReset(form);
  return (
    <Fold label="Suggest an idea" open={first || wrong(form)}>
      <Form action={to} keepScroll className="form" {...reset}>
        <input type="hidden" name="do" value="idea_add" />
        <FormErrors form={form} />
        <Field field={form.fields.title} />
        <PlacePicker form={form} label="Where (optional)" />
        <Field field={form.fields.notes} />
        <div className="form-actions"><button type="submit" className="button">Suggest</button></div>
      </Form>
    </Fold>
  );
}
