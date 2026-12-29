/* The Tasks and Ideas tabs of a group trip. */
import { Field, Fields, FormErrors, PlacePicker, type DjangoForm } from "./Form";
import { type Author, Avatar, Fold, type Me, Section, useFormReset } from "./GroupBits";
import { Icon } from "./Icon";
import { Prose } from "./bits";
import { Form, PostButton } from "../lib/router";
import { t, T, tn } from "../../i18n";

export interface Task {
  id: number; title: string; notes: string; assignee: Author | null; mine: boolean; due: string; overdue: boolean;
  done: boolean; done_by: string; url: string; edit_url: string | null;
}
export interface Idea {
  id: number; title: string; notes: string; place: string; status: "open" | "accepted" | "dropped"; status_label: string;
  votes: number; voted: boolean; by: string; can_vote: boolean; can_accept: boolean; can_drop: boolean; can_reopen: boolean;
}

const wrong = (form: DjangoForm) => form.errors.length > 0 || Object.values(form.fields).some((f) => f.errors.length > 0);

function TaskRow({ task, me, to }: { task: Task; me: Me; to: string }) {
  return (
    <li data-opens={task.url} className={`g-task${task.done ? " done" : ""}${task.mine && !task.done ? " mine" : ""}`}>
      {me.can_post ? (
        <PostButton to={to} data={{ do: "task_done", id: task.id, done: task.done ? 0 : 1 }} className="g-check"
          role="checkbox" aria-checked={task.done} aria-label={task.done ? t("Not done after all: {title}", { title: task.title }) : t("Done: {title}", { title: task.title })}>
          {task.done && <Icon name="tick" />}
        </PostButton>
      ) : <span className="g-check still" aria-hidden="true">{task.done && <Icon name="tick" />}</span>}
      <div className="g-task-main">
        <div className="g-task-title"><a href={task.url}>{task.title}</a></div>
        <Prose text={task.notes} links className="small muted" />
        <div className="small muted g-task-meta">
          {task.done ? (task.done_by ? t("Done by {done_by}", { done_by: task.done_by }) : t("Done"))
            : <>
              {task.assignee ? (task.mine ? t("Yours") : task.assignee.name) : t("Anyone")}
              {task.due && <> · <span className={task.overdue ? "hot" : undefined}>{task.overdue ? t("was due {date}", { date: task.due }) : t("by {date}", { date: task.due })}</span></>}
            </>}
        </div>
      </div>
      {task.assignee && !task.done && <Avatar who={task.assignee} small />}
      {task.edit_url && <a className="g-tool" href={task.edit_url} aria-label={t("Edit: {title}", { title: task.title })}><Icon name="edit" /></a>}
    </li>
  );
}

export function GroupTasks({ tasks, me, to, form }: { tasks: Task[]; me: Me; to: string; form: DjangoForm | null }) {
  const open = tasks.filter((t) => !t.done);
  const done = tasks.filter((t) => t.done);
  return (
    <Section title={t("Tasks")} count={open.length || undefined}>
      {form && <AddTask form={form} to={to} first={tasks.length === 0} />}
      {tasks.length === 0 && !form && <p className="empty">{t("No tasks yet.")}</p>}
      {open.length > 0 && <ul className="g-tasks card">{open.map((t) => <TaskRow key={t.id} task={t} me={me} to={to} />)}</ul>}
      {open.length === 0 && tasks.length > 0 && <p className="empty">{t("Everything is done.")}</p>}
      {done.length > 0 && (
        <details className="g-done">
          <summary>{tn("{n} task done", "{n} tasks done", done.length)}</summary>
          <ul className="g-tasks card">{done.map((t) => <TaskRow key={t.id} task={t} me={me} to={to} />)}</ul>
        </details>
      )}
      <p className="muted small"><T text="A task given to you also shows on your own <a>To do</a> page. Passport and visa checks stay on each person's own list." a={<a href="/todo/" />} /></p>
    </Section>
  );
}

function AddTask({ form, to, first }: { form: DjangoForm; to: string; first: boolean }) {
  const reset = useFormReset(form);
  return (
    <Fold label={t("Add a task")} open={first || wrong(form)}>
      <Form action={to} keepScroll className="form" {...reset}>
        <input type="hidden" name="do" value="task_add" />
        <FormErrors form={form} />
        <Field field={form.fields.title} />
        <Fields form={form} names={["assignee", "due"]} />
        <div className="form-actions"><button type="submit" className="button">{t("Add task")}</button></div>
      </Form>
    </Fold>
  );
}

export function GroupIdeas({ ideas, me, to, form }: { ideas: Idea[]; me: Me; to: string; form: DjangoForm | null }) {
  const open = ideas.filter((i) => i.status === "open");
  const decided = ideas.filter((i) => i.status !== "open");
  return (
    <Section title={t("Ideas")} count={open.length || undefined}>
      {form && <AddIdea form={form} to={to} first={ideas.length === 0} />}
      {open.length === 0 && <p className="empty">{ideas.length ? t("No open ideas.") : t("No ideas yet. Suggest a place or something to do, and see who's in.")}</p>}
      <ul className="g-ideas">
        {open.map((i) => <IdeaCard key={i.id} i={i} to={to} />)}
      </ul>
      {decided.length > 0 && (
        <details className="g-done">
          <summary>{tn("{n} idea decided", "{n} ideas decided", decided.length)}</summary>
          <ul className="g-ideas">{decided.map((i) => <IdeaCard key={i.id} i={i} to={to} />)}</ul>
        </details>
      )}
      {me.can_manage && open.some((i) => !i.place) && (
        <p className="muted small">{t("An idea with a place can go straight onto the route. For the others, add the stop or task by hand.")}</p>
      )}
    </Section>
  );
}

function IdeaCard({ i, to }: { i: Idea; to: string }) {
  return (
    <li className={`card g-idea is-${i.status}`}>
      {i.can_vote ? (
        <PostButton to={to} data={{ do: "idea_vote", id: i.id, on: i.voted ? 0 : 1 }} className={`g-vote${i.voted ? " on" : ""}`}
          aria-pressed={i.voted} aria-label={`${i.voted ? t("Take back your vote for {title}", { title: i.title }) : t("Vote for {title}", { title: i.title })}. ${tn("{n} vote", "{n} votes", i.votes)}`}>
          <Icon name="chevron" className="up" /><b>{i.votes}</b>
        </PostButton>
      ) : <span className="g-vote still" aria-label={tn("{n} vote", "{n} votes", i.votes)}><b>{i.votes}</b></span>}
      <div className="g-idea-main">
        <h3>{i.title}</h3>
        {i.place && <div className="small"><Icon name="pin" className="inline" /> {i.place}</div>}
        <Prose text={i.notes} links className="small" />
        <div className="small muted">
          {i.by && <><T text="Suggested by {by}" by={i.by} /></>}
          {i.status !== "open" && <> · <span className={`pill ${i.status === "accepted" ? "new" : "possible"}`}>{i.status_label}</span></>}
        </div>
        {(i.can_accept || i.can_drop || i.can_reopen) && (
          <div className="g-idea-actions">
            {i.can_accept && <PostButton to={to} data={{ do: "idea_accept", id: i.id }} className="button small">{t("Add to the route")}</PostButton>}
            {i.can_drop && <PostButton to={to} data={{ do: "idea_drop", id: i.id }} className="link muted" danger confirm={t("Drop “{title}”?", { title: i.title })}>{t("Drop")}</PostButton>}
            {i.can_reopen && <PostButton to={to} data={{ do: "idea_reopen", id: i.id }} className="link">{t("Open again")}</PostButton>}
          </div>
        )}
      </div>
    </li>
  );
}

function AddIdea({ form, to, first }: { form: DjangoForm; to: string; first: boolean }) {
  const reset = useFormReset(form);
  return (
    <Fold label={t("Suggest an idea")} open={first || wrong(form)}>
      <Form action={to} keepScroll className="form" {...reset}>
        <input type="hidden" name="do" value="idea_add" />
        <FormErrors form={form} />
        <Field field={form.fields.title} />
        <PlacePicker form={form} label={t("Where (optional)")} />
        <Field field={form.fields.notes} />
        <div className="form-actions"><button type="submit" className="button">{t("Suggest")}</button></div>
      </Form>
    </Fold>
  );
}
