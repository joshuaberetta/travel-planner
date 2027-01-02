/* A group trip: one page for everyone on it, at their role. What each person
   may see and do is decided on the server (travel/group.py); this draws it. */
import { useEffect, useState } from "react";
import type { DjangoForm } from "@/components/Form";
import { Avatars, type Me, type Member } from "@/components/GroupBits";
import { type BookingsData, type Budgets, GroupBookings } from "@/components/GroupBookings";
import { type FeedAssistant, GroupFeed, type Message } from "@/components/GroupFeed";
import { GroupRoute, type Stop } from "@/components/GroupRoute";
import { GroupIdeas, GroupTasks, type Idea, type Task } from "@/components/GroupTasks";
import { Icon } from "@/components/Icon";
import { type PackingData, PackingCard } from "@/components/PackingCard";
import { Back } from "@/components/bits";
import { ShareCard } from "@/components/ShareCard";
import { reload, useRouter } from "@/lib/router";
import "../../../styles/group.css";
import { msg, t, tn } from "../../../i18n";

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
  feed: { messages: Message[]; unread: number; assistant: FeedAssistant };
  forms: { stop: DjangoForm; task: DjangoForm; idea: DjangoForm; msg: DjangoForm } | null;
  urls: { self: string; people: string; me: string; costs: string };
  /** The viewer's own lists, when they have packing lists on. */
  packing: PackingData | null;
  tab: Tab;
}

const TABS: { key: Tab; label: string; icon: string }[] = [
  { key: "route", label: msg("Route"), icon: "pin" },
  { key: "tasks", label: msg("Tasks"), icon: "check" },
  { key: "ideas", label: msg("Ideas"), icon: "star" },
  { key: "bookings", label: msg("Bookings"), icon: "case" },
  { key: "feed", label: msg("Feed"), icon: "chat" },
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
    tasks: props.tasks.filter((task) => !task.done && task.mine).length,
    feed: tab === "feed" ? 0 : props.feed.unread,
  };

  // The picture to post: the route and how many are going. No names: those are the others' to share.
  const onMap = props.stops.filter((s) => s.lat || s.lng);
  const card = () => {
    const lands = [...new Set(onMap.map((s) => s.country).filter(Boolean))];
    return {
      kicker: trip.dates || t("Group trip"),
      title: trip.title,
      numbers: [
        [String(onMap.length), tn("stop", "stops", onMap.length)],
        [String(lands.length), tn("country", "countries", lands.length)],
        [String(members.length), tn("person", "people", members.length)],
      ] as [string, string][],
      fills: Object.fromEntries(lands.map((c) => [c, "#cfa544"])),
      pins: onMap.map((s) => ({ lng: s.lng, lat: s.lat })),
      route: true,
      items: onMap.map((s, i) => `${i + 1} ${s.place}`),
      more: (n: number) => t("and {n} more", { n }),
    };
  };

  return (
    <div className={`group-trip tab-${tab}`}>
      <Back href="/trips/">{t("All trips")}</Back>
      <header className="g-head">
        <div className="g-head-text">
          <h1>{trip.title}</h1>
          <p className="muted">
            {trip.dates || t("Dates not set yet")} · {t("Group trip")}
            {me.role !== "member" && <> · <span className="pill possible">{me.role === "organiser" ? t("You organise") : me.role === "co_organiser" ? t("You co-organise") : t("View only")}</span></>}
          </p>
        </div>
        <a className="g-people" href={urls.people} aria-label={props.invited
          ? t("People on this trip: {members}, {invited} invited", { members: members.length, invited: props.invited })
          : t("People on this trip: {members}", { members: members.length })}>
          <Avatars people={members} max={5} />
          <span className="small">{members.length}{props.invited > 0 && ` + ${t("{invited} invited", { invited: props.invited })}`}</span>
          <Icon name="chevron" />
        </a>
      </header>
      <div className="g-links small">
        <a href={urls.me}>{t("Your part: dates, budget, emails")}</a>
        {trip.private_url && <a href={trip.private_url}>{t("Your private side of this trip")}</a>}
        {onMap.length > 0 && <ShareCard filename="group-trip" build={card} label={t("Share the route")} />}
      </div>

      {props.packing && <PackingCard data={props.packing} small />}

      <nav className="g-tabs" aria-label={t("Parts of the trip")}>
        {TABS.map((item) => (
          <button key={item.key} type="button" aria-current={tab === item.key ? "page" : undefined} onClick={() => go(item.key)}>
            <Icon name={item.icon} /><span>{t(item.label)}</span>
            {!!counts[item.key] && <b className="g-count" aria-label={item.key === "feed" ? t("{counts} unread", { counts: counts[item.key] }) : t("{counts} for you", { counts: counts[item.key] })}>{counts[item.key]}</b>}
          </button>
        ))}
        <a href={urls.costs} className="g-tab-link"><Icon name="wallet" /><span>{t("Costs")}</span></a>
      </nav>

      {tab === "route" && <GroupRoute stops={props.stops} members={members} me={me} to={urls.self} form={props.forms?.stop ?? null} myStays={props.my_stays} />}
      {tab === "tasks" && <GroupTasks tasks={props.tasks} me={me} to={urls.self} form={props.forms?.task ?? null} />}
      {tab === "ideas" && <GroupIdeas ideas={props.ideas} me={me} to={urls.self} form={props.forms?.idea ?? null} />}
      {tab === "bookings" && <GroupBookings data={props.bookings} budgets={props.budgets} members={members} me={me} to={urls.self} meUrl={urls.me} />}
      {tab === "feed" && <GroupFeed messages={props.feed.messages} assistant={props.feed.assistant} members={members} me={me} to={urls.self} form={props.forms?.msg ?? null} />}
    </div>
  );
}
