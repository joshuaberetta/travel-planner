import { type ReactNode, useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icon";
import { Form, takeNotes, useRouter, useShared } from "../lib/router";
import { remember, toggleTheme } from "../lib/theme";
import type { Shared } from "../types";

const root = document.documentElement;
const PLANS = /^\/(map\/|stays\/|lines\/)?$/;

/** The frame around every page: the menu when signed in, a plain top bar when not. */
export function Layout({ children, wide }: { children: ReactNode; wide?: boolean }) {
  const shared = useShared();
  useEffect(() => { document.body.classList.toggle("app", !!shared.user); }, [shared.user]);
  return (
    <>
      <div id="route-status" className="sr" role="status" aria-live="polite" />
      <Progress />
      {shared.user ? <Menu /> : <TopBar />}
      <div className="page" id="main" tabIndex={-1}>
        {shared.nav && shared.nav.tabs.length > 0 && <Tabs tabs={shared.nav.tabs} />}
        <Messages />
        <main className={wide ? "container wide" : "container"}>{children}</main>
        <Footer />
      </div>
    </>
  );
}

function Progress() {
  const { busy } = useRouter();
  const [show, setShow] = useState(false);
  // Only for waits long enough to notice.
  useEffect(() => {
    if (!busy) { setShow(false); return; }
    const t = setTimeout(() => setShow(true), 180);
    return () => clearTimeout(t);
  }, [busy]);
  return <div className={`progress${show ? " on" : ""}`} aria-hidden="true" />;
}

function Messages() {
  const { page } = useRouter();
  const [list, setList] = useState<(Shared["messages"][number] & { id: number })[]>([]);
  const next = useRef(0);
  useEffect(() => {
    const fresh = [...page.shared.messages, ...takeNotes()].map((m) => ({ ...m, id: next.current++ }));
    if (!fresh.length) return;
    setList((old) => [...old, ...fresh].slice(-4));
    const ids = new Set(fresh.filter((m) => m.level !== "error").map((m) => m.id));
    const t = setTimeout(() => setList((old) => old.filter((m) => !ids.has(m.id))), 6000);
    return () => clearTimeout(t);
  }, [page]);
  // Messages raised in the browser arrive without a new page.
  const { busy } = useRouter();
  useEffect(() => {
    const notes = takeNotes();
    if (notes.length) setList((old) => [...old, ...notes.map((m) => ({ ...m, id: next.current++ }))].slice(-4));
  }, [busy]);
  if (!list.length) return null;
  return (
    <div className="messages" aria-live="polite">
      {list.map((m) => (
        <div key={m.id} className={`message ${m.level}`} role={m.level === "error" ? "alert" : "status"}>
          <span>{m.text}</span>
          <button type="button" className="message-close" aria-label="Dismiss"
            onClick={() => setList((old) => old.filter((x) => x.id !== m.id))}><Icon name="close" /></button>
        </div>
      ))}
    </div>
  );
}

function Tabs({ tabs }: { tabs: NonNullable<Shared["nav"]>["tabs"] }) {
  // Timeline, Lines, Map and List share their filters: keep them when switching.
  const keep = (ev: React.MouseEvent<HTMLAnchorElement>) => {
    if (PLANS.test(location.pathname)) ev.currentTarget.search = location.search;
  };
  return (
    <nav className="tabs" aria-label="Views">
      {tabs.map((t) => (
        <a key={t.url} href={t.url} aria-current={t.current ? "page" : undefined} onClick={keep}>{t.label}</a>
      ))}
    </nav>
  );
}

function Avatar({ user, ...rest }: { user: NonNullable<Shared["user"]> } & React.HTMLAttributes<HTMLSpanElement>) {
  return (
    <span className="avatar" style={{ "--c": user.colour } as React.CSSProperties} {...rest}>
      {user.name.slice(0, 1).toUpperCase()}
    </span>
  );
}

function Menu() {
  const shared = useShared();
  const user = shared.user!;
  const nav = shared.nav!;
  const { page } = useRouter();
  const [small, setSmall] = useState(root.classList.contains("side-small"));
  const [sheet, setSheet] = useState(false);
  const side = useRef<HTMLElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  const by = (key: string) => nav.items.find((i) => i.key === key);
  const current = (i: { active: boolean; exact: boolean }) => (i.active ? (i.exact ? "page" : "true") : undefined);

  useEffect(() => {
    root.classList.toggle("sheet-open", sheet);
    const main = document.getElementById("main");
    if (main) main.inert = sheet;
    if (sheet) side.current?.focus();
  }, [sheet]);
  // Choosing something in the sheet closes it; so does Escape, or the screen getting wide.
  useEffect(() => { setSheet(false); }, [page.url]);
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") close(); };
    const phone = matchMedia("(max-width: 760px)");
    const onWide = () => setSheet(false);
    document.addEventListener("keydown", onKey);
    phone.addEventListener("change", onWide);
    return () => { document.removeEventListener("keydown", onKey); phone.removeEventListener("change", onWide); };
  });
  const close = () => { if (sheet) { setSheet(false); more.current?.focus(); } };
  const fold = () => {
    const now = !small;
    root.classList.toggle("side-small", now);
    remember("sidebar", now ? "small" : "wide");
    setSmall(now);
  };
  const waiting = ["overlaps", "people", "drafts"].some((k) => by(k)?.count);
  const todo = by("todo"), plans = by("plans"), dashboard = by("dashboard");

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="phonebar">
        <a className="brand" href="/">✈︎ {shared.site.name}</a>
        <a href="/profile/" aria-label="Your profile"><Avatar user={user} /></a>
      </header>

      <aside className="sidebar" id="sidebar" aria-label="Menu" tabIndex={-1} ref={side}>
        <div className="side-head">
          <a className="brand" href="/" aria-label={shared.site.name}>
            <span aria-hidden="true">✈︎</span> <span className="word">{shared.site.name}</span>
          </a>
          <button type="button" className="side-toggle" aria-controls="sidebar" aria-expanded={!small}
            aria-label={small ? "Expand menu" : "Collapse menu"} onClick={fold}><Icon name="panel" /></button>
          <button type="button" className="sheet-close" aria-label="Close menu" onClick={close}><Icon name="close" /></button>
        </div>
        <a className="button add" href="/stays/new/" data-tip="Add a stay"><Icon name="plus" /><span className="label">Add a stay</span></a>
        <nav className="side-nav" aria-label="Main">
          {nav.items.map((i) => (
            <a key={i.key} href={i.url} data-tip={i.label} aria-current={current(i)}>
              <Icon name={i.icon} />
              <span className="label">{i.label}{i.count > 0 && <> <span className="badge" title={i.count_title}>{i.count}</span></>}</span>
            </a>
          ))}
        </nav>
        <div className="side-foot">
          <a href="/profile/" data-tip="Profile and settings" aria-current={nav.page === "profile" ? "page" : undefined}>
            <Avatar user={user} aria-hidden="true" />
            <span className="label">{user.name}<small>Profile and settings</small></span>
          </a>
          <button type="button" data-tip="Dark or light" onClick={toggleTheme}>
            <Icon name="moon" className="when-light" /><Icon name="sun" className="when-dark" />
            <span className="label"><span className="when-light">Dark mode</span><span className="when-dark">Light mode</span></span>
          </button>
          {user.staff && <a href="/admin/" data-tip="Admin"><Icon name="shield" /><span className="label">Admin</span></a>}
          <Form action="/accounts/logout/" native>
            <button type="submit" data-tip="Sign out"><Icon name="out" /><span className="label">Sign out</span></button>
          </Form>
        </div>
      </aside>
      <div className="scrim" onClick={close} />

      <nav className="tabbar" aria-label="Quick menu" inert={sheet}>
        {dashboard && <a href={dashboard.url} aria-current={current(dashboard)}><Icon name="home" />Home</a>}
        {plans && <a href={plans.url} aria-current={current(plans)}><Icon name="timeline" />Plans</a>}
        <a className="tab-add" href="/stays/new/" aria-label="Add a stay"><Icon name="plus" /></a>
        {todo && (
          <a href={todo.url} aria-current={current(todo)}><Icon name="check" />To do
            {todo.count > 0 && <span className="notice"><span className="sr">{todo.count} urgent</span></span>}
          </a>
        )}
        <button type="button" ref={more} aria-controls="sidebar" aria-expanded={sheet} onClick={() => setSheet(true)}>
          <Icon name="menu" />More{waiting && <span className="notice"><span className="sr">something new</span></span>}
        </button>
      </nav>
    </>
  );
}

function TopBar() {
  const { site } = useShared();
  return (
    <header className="topbar">
      <a className="brand" href="/" data-native>✈︎ {site.name}</a>
      <nav className="nav-public">
        <button type="button" className="theme-button" aria-label="Switch between dark and light" onClick={toggleTheme}>
          <Icon name="moon" className="when-light" /><Icon name="sun" className="when-dark" />
        </button>
        {site.billing && <a href="/pricing/">Pricing</a>}
        <a href="/accounts/login/">Sign in</a>
        {site.signup_open && <a className="button small" href="/accounts/signup/">Sign up</a>}
      </nav>
    </header>
  );
}

function Footer() {
  const { site } = useShared();
  return (
    <footer className="site-footer">
      {site.billing && <><a href="/pricing/">Pricing</a> · </>}
      <a href="/terms/">Terms</a> · <a href="/privacy/">Privacy</a> ·{" "}
      {site.billing && <><a href="/refunds/">Refunds</a> · </>}
      <a href="/contact/">Contact</a>
    </footer>
  );
}
