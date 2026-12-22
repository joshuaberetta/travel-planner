/* A group trip: one page for everyone on it, at their role. What each person
   may see and do is decided on the server (travel/group.py); this draws it. */
import { useEffect, useState } from "react";
import type { DjangoForm } from "@/components/Form";
import { Avatars, type Me, type Member } from "@/components/GroupBits";
import { type BookingsData, type Budgets, GroupBookings } from "@/components/GroupBookings";
import { GroupFeed, type Message } from "@/components/GroupFeed";
import { GroupRoute, type Stop } from "@/components/GroupRoute";
import { GroupIdeas, GroupTasks, type Idea, type Task } from "@/components/GroupTasks";
import { Icon } from "@/components/Icon";
import { Back } from "@/components/bits";
import { reload, useRouter } from "@/lib/router";
import "../../../styles/group.css";

type Tab = "route" | "tasks" | "ideas" | "bookings" | "feed";

interface Props {
  trip: { code: string; title: string; dates: string; private_url: string | null };
  me: Me;
  members: Member[];
  invited: number;
  stops: Stop[];
  my_stays: { id: number; label: string }[];
  tasks: Task[];
  ideas: Idea[];
  bookings: BookingsData;
  budgets: Budgets;
  feed: { messages: Message[]; unread: number };
  forms: { stop: DjangoForm; task: DjangoForm; idea: DjangoForm; msg: DjangoForm } | null;
  urls: { self: string; people: string; me: string; costs: string };
  tab: Tab;
}

const TABS: { key: Tab; label: string; icon: string }[] = [
  { key: "route", label: "Route", icon: "pin" },
  { key: "tasks", label: "Tasks", icon: "check" },
  { key: "ideas", label: "Ideas", icon: "star" },
  { key: "bookings", label: "Bookings", icon: "case" },
  { key: "feed", label: "Feed", icon: "chat" },
];
const REFRESH = 20_000;

export default function GroupTrip(props: Props) {
  const { trip, me, members, urls } = props;
  const [tab, setTab] = useState<Tab>(props.tab);
  const { busy } = useRouter();
  useEffect(() => setTab(props.tab), [props.tab]);
  // Keep the tab in the address, so a refresh (ours or the browser's) comes back to it.
  useEffect(() => {
    if (location.pathname === urls.self && location.search !== `?tab=${tab}`) history.replaceState(history.state, "", `${urls.self}?tab=${tab}`);
  });

  // Other people change this page: fetch it again every so often while it's in view.
  useEffect(() => {
    const again = () => { if (document.visibilityState === "visible" && !busy) void reload(); };
    const timer = setInterval(again, REFRESH);
    return () => clearInterval(timer);
  }, [busy]);

  const go = (next: Tab) => {
    setTab(next);
    history.replaceState(history.state, "", `${urls.self}?tab=${next}`);  // before the reload below reads it
    if (next === "feed") void reload();  // tells the server the feed was read
    else window.scrollTo({ top: 0 });
  };

  const counts: Partial<Record<Tab, number>> = {
    tasks: props.tasks.filter((t) => !t.done && t.mine).length,
    feed: tab === "feed" ? 0 : props.feed.unread,
  };

  return (
    <div className={`group-trip tab-${tab}`}>
      <Back href="/trips/">All trips</Back>
      <header className="g-head">
        <div className="g-head-text">
          <h1>{trip.title}</h1>
          <p className="muted">
            {trip.dates || "Dates not set yet"} · Group trip
            {me.role !== "member" && <> · <span className="pill possible">{me.role === "organiser" ? "You organise" : "View only"}</span></>}
          </p>
        </div>
        <a className="g-people" href={urls.people} aria-label={`People on this trip: ${members.length}${props.invited ? `, ${props.invited} invited` : ""}`}>
          <Avatars people={members} max={5} />
          <span className="small">{members.length}{props.invited > 0 && ` + ${props.invited} invited`}</span>
          <Icon name="chevron" />
        </a>
      </header>
      <div className="g-links small">
        <a href={urls.me}>Your part: dates, budget, emails</a>
        {trip.private_url && <a href={trip.private_url}>Your private side of this trip</a>}
      </div>

      <nav className="g-tabs" aria-label="Parts of the trip">
        {TABS.map((t) => (
          <button key={t.key} type="button" aria-current={tab === t.key ? "page" : undefined} onClick={() => go(t.key)}>
            <Icon name={t.icon} /><span>{t.label}</span>
            {!!counts[t.key] && <b className="g-count" aria-label={t.key === "feed" ? `${counts[t.key]} unread` : `${counts[t.key]} for you`}>{counts[t.key]}</b>}
          </button>
        ))}
        <a href={urls.costs} className="g-tab-link"><Icon name="wallet" /><span>Costs</span></a>
      </nav>

      {tab === "route" && <GroupRoute stops={props.stops} members={members} me={me} to={urls.self} form={props.forms?.stop ?? null} myStays={props.my_stays} />}
      {tab === "tasks" && <GroupTasks tasks={props.tasks} me={me} to={urls.self} form={props.forms?.task ?? null} />}
      {tab === "ideas" && <GroupIdeas ideas={props.ideas} me={me} to={urls.self} form={props.forms?.idea ?? null} />}
      {tab === "bookings" && <GroupBookings data={props.bookings} budgets={props.budgets} members={members} me={me} to={urls.self} meUrl={urls.me} />}
      {tab === "feed" && <GroupFeed messages={props.feed.messages} members={members} me={me} to={urls.self} form={props.forms?.msg ?? null} />}
    </div>
  );
}
