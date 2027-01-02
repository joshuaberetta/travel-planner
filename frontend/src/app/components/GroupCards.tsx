/* Group trips where they show outside their own pages: on Trips and To do. */
import { Avatars } from "./GroupBits";
import { Icon } from "./Icon";
import { PostButton } from "../lib/router";
import "../../styles/group.css";
import { T, t, route } from "../../i18n";

export interface GroupTripCard {
  id: number; title: string; url: string; dates: string; places: string[]; role: string; role_label: string;
  members: { name: string; colour: string }[]; unread: number;
}
export interface Invitation { trip: string; by: string; role_label: string; url: string }
export interface GroupTask { id: number; title: string; trip: string; url: string; page: string; action: string; due: string; overdue: boolean }

export function GroupTripCards({ trips, invitations }: { trips: GroupTripCard[]; invitations: Invitation[] }) {
  if (!trips.length && !invitations.length) return null;
  return (
    <section className="g-cards">
      {invitations.map((i) => (
        <a key={i.url} className="card g-invitation" href={i.url}>
          <Icon name="people" />
          <span><strong>{i.by ? t("{by} invited you to “{trip}”", { by: i.by, trip: i.trip }) : t("You're invited to “{trip}”", { trip: i.trip })}</strong><br />
            <span className="muted small"><T text="{role_label}. Open to see what joining means." role_label={i.role_label} /></span></span>
          <span className="button small">{t("Open")}</span>
        </a>
      ))}
      {trips.length > 0 && (
        <>
          <h2>{t("Group trips")}</h2>
          <div className="trip-grid">
            {trips.map((g) => (
              <a key={g.id} className="card trip-card g-trip-card" href={g.url}>
                <span className="g-trip-card-top">
                  <strong>{g.title}</strong>
                  {g.unread > 0 && <b className="g-count" aria-label={t("{unread} unread", { unread: g.unread })}>{g.unread}</b>}
                </span>
                <span className="muted small">{g.dates || t("Dates not set")}{g.role !== "member" && ` · ${g.role === "organiser" ? t("You organise") : g.role === "co_organiser" ? t("You co-organise") : t("View only")}`}</span>
                {g.places.length > 0 && <span className="small">{route(g.places)}</span>}
                <Avatars people={g.members} small />
              </a>
            ))}
          </div>
        </>
      )}
    </section>
  );
}

/** Tasks given to me on group trips, on my own To do page. */
export function GroupTodo({ tasks }: { tasks: GroupTask[] }) {
  if (!tasks.length) return null;
  return (
    <section>
      <h2 className="todo-group"><T text="From your group trips <small>{count}</small>" small={<small />} count={tasks.length} /></h2>
      <ul className="g-tasks card g-todo">
        {tasks.map((task) => (
          <li key={task.id} className="g-task">
            <PostButton to={task.action} data={{ do: "task_done", id: task.id, next: "/todo/" }} className="g-check" aria-label={t("Done: {title}", { title: task.title })}>{null}</PostButton>
            <div className="g-task-main">
              <div className="g-task-title"><a href={task.page}>{task.title}</a></div>
              <div className="small muted">
                <a href={task.url}>{task.trip}</a>{task.due && <> · <span className={task.overdue ? "hot" : undefined}>{task.overdue ? t("was due {date}", { date: task.due }) : t("by {date}", { date: task.due })}</span></>}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
