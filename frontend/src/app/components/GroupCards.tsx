/* Group trips where they show outside their own pages: on Trips and To do. */
import { Avatars } from "./GroupBits";
import { Icon } from "./Icon";
import { PostButton } from "../lib/router";
import "../../styles/group.css";

export interface GroupTripCard {
  id: number; title: string; url: string; dates: string; places: string[]; role: string; role_label: string;
  members: { name: string; colour: string }[]; unread: number;
}
export interface Invitation { trip: string; by: string; role_label: string; url: string }
export interface GroupTask { id: number; title: string; trip: string; url: string; action: string; due: string; overdue: boolean }

export function GroupTripCards({ trips, invitations }: { trips: GroupTripCard[]; invitations: Invitation[] }) {
  if (!trips.length && !invitations.length) return null;
  return (
    <section className="g-cards">
      {invitations.map((i) => (
        <a key={i.url} className="card g-invitation" href={i.url}>
          <Icon name="people" />
          <span><strong>{i.by ? `${i.by} invited you to “${i.trip}”` : `You're invited to “${i.trip}”`}</strong><br />
            <span className="muted small">{i.role_label}. Open to see what joining means.</span></span>
          <span className="button small">Open</span>
        </a>
      ))}
      {trips.length > 0 && (
        <>
          <h2>Group trips</h2>
          <div className="trip-grid">
            {trips.map((t) => (
              <a key={t.id} className="card trip-card g-trip-card" href={t.url}>
                <span className="g-trip-card-top">
                  <strong>{t.title}</strong>
                  {t.unread > 0 && <b className="g-count" aria-label={`${t.unread} unread`}>{t.unread}</b>}
                </span>
                <span className="muted small">{t.dates || "Dates not set"}{t.role !== "member" && ` · ${t.role === "organiser" ? "You organise" : "View only"}`}</span>
                {t.places.length > 0 && <span className="small">{t.places.join(" → ")}</span>}
                <Avatars people={t.members} small />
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
      <h2 className="todo-group">From your group trips <small>{tasks.length}</small></h2>
      <ul className="g-tasks card g-todo">
        {tasks.map((t) => (
          <li key={t.id} className="g-task">
            <PostButton to={t.action} data={{ do: "task_done", id: t.id, next: "/todo/" }} className="g-check" aria-label={`Done: ${t.title}`}>{null}</PostButton>
            <div className="g-task-main">
              <div className="g-task-title">{t.title}</div>
              <div className="small muted">
                <a href={t.url}>{t.trip}</a>{t.due && <> · <span className={t.overdue ? "hot" : undefined}>{t.overdue ? "was due" : "by"} {t.due}</span></>}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
