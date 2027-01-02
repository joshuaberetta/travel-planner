import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { Globe } from "../components/Globe";
import { HeaderMark } from "../components/LogoMark";
import { here } from "../components/bits";
import { DevicePrompt } from "../components/Device";
import { Icon } from "../components/Icon";
import { Dock, openVee } from "./Dock";
import { Form, takeNotes, useRouter, useShared } from "../lib/router";
import { bringAlong, useUnread } from "../lib/assistant";
import { remember, toggleTheme } from "../lib/theme";
import type { Shared } from "../types";
import { LANGUAGES, language, T, t } from "../../i18n";

const root = document.documentElement;
const PLANS = /^\/(map\/|stays\/|lines\/)?$/;

/** The frame around every page: the menu when signed in, a plain top bar when not. */
export function Layout({ children, wide }: { children: ReactNode; wide?: boolean }) {
  const shared = useShared();
  useEffect(() => { document.body.classList.toggle("app", !!shared.user); }, [shared.user]);
  // A menu too long for the window scrolls to the page you are on.
  const { page: shown } = useRouter();
  useEffect(() => {
    document.querySelector('.side-nav [aria-current="page"]')?.scrollIntoView({ block: "nearest" });
  }, [shown.url]);
  return (
    <>
      <div id="route-status" className="sr" role="status" aria-live="polite" />
      <Progress />
      {shared.user ? <Menu /> : <TopBar />}
      <div className="page" id="main" tabIndex={-1}>
        {shared.nav && shared.nav.tabs.length > 0 && <Tabs tabs={shared.nav.tabs} />}
        {shared.nav?.views && shared.nav.views.length > 0 && (
          <nav className="subtabs" aria-label={t("Views of this tab")}>
            {shared.nav.views.map((v) => <a key={v.url} href={v.url} aria-current={v.current ? "page" : undefined}>{v.label}</a>)}
          </nav>
        )}
        <Messages />
        <main className={wide ? "container wide" : "container"}>
          {/* On the page the Home Screen app opens on. */}
          {shared.user && /^\/(\?|$)/.test(shown.url) && <DevicePrompt />}
          {children}
        </main>
        <Footer />
      </div>
      {shared.user?.assistant && <Dock />}
    </>
  );
}

function Progress() {
  const { busy } = useRouter();
  const [show, setShow] = useState(false);
  // Only for waits long enough to notice.
  useEffect(() => {
    if (!busy) { setShow(false); return; }
    const timer = setTimeout(() => setShow(true), 180);
    return () => clearTimeout(timer);
  }, [busy]);
  return <div className={`progress${show ? " on" : ""}`} aria-hidden="true" />;
}

/** The header's logo moves too when a page takes long to come. */
function Mark() {
  const { going } = useRouter();
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!going) { setSlow(false); return; }
    const timer = setTimeout(() => setSlow(true), 600);
    return () => clearTimeout(timer);
  }, [going]);
  return <HeaderMark working={slow} />;
}

function Messages() {
  const { page } = useRouter();
  const [list, setList] = useState<(Shared["messages"][number] & { id: number })[]>([]);
  const next = useRef(0);
  // Timers outlive a move to the next page, so a note never stays for good.
  const fade = useCallback((ids: Set<number>) => {
    if (ids.size) setTimeout(() => setList((old) => old.filter((m) => !ids.has(m.id))), 6000);
  }, []);
  // Only the newest notes show. A new page starts clean: an error from the
  // one before is not left beside what this page says.
  const show = useCallback((notes: Shared["messages"], clean = false) => {
    if (notes.some((m) => m.level === "clear")) setList((old) => old.filter((m) => m.level !== "error"));
    const fresh = notes.filter((m) => m.level !== "clear").map((m) => ({ ...m, id: next.current++ }));
    if (!fresh.length && !clean) return;
    setList((old) => (clean || fresh.length ? fresh : old).slice(-3));
    fade(new Set(fresh.filter((m) => m.level !== "error").map((m) => m.id)));
  }, [fade]);
  useEffect(() => { show([...page.shared.messages, ...takeNotes()], true); }, [page, show]);
  // Messages raised in the browser arrive without a new page.
  const { busy, notes } = useRouter();
  useEffect(() => {
    show(takeNotes());
  }, [busy, notes, show]);
  if (!list.length) return null;
  return (
    <div className="messages" aria-live="polite">
      {list.map((m) => (
        <div key={m.id} className={`message ${m.level}`} role={m.level === "error" ? "alert" : "status"}>
          <span>{m.text}</span>
          <button type="button" className="message-close" aria-label={t("Dismiss")}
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
    <nav className="tabs" aria-label={t("Views")}>
      {tabs.map((tab) => (
        <a key={tab.url} href={tab.url} aria-current={tab.current ? "page" : undefined} onClick={keep}>{tab.label}{tab.mark && <span className="notice inline"><span className="sr">{t("something new")}</span></span>}</a>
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
  const [open, setOpen] = useState(false);
  const [away, setAway] = useState(false);
  const side = useRef<HTMLElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  const account = useRef<HTMLDivElement>(null);
  const accountButton = useRef<HTMLButtonElement>(null);
  const by = (key: string) => nav.items.find((i) => i.key === key);
  const current = (i: { active: boolean; exact: boolean }) => (i.active ? (i.exact ? "page" : "true") : undefined);

  useEffect(() => {
    root.classList.toggle("sheet-open", sheet);
    const main = document.getElementById("main");
    if (main) main.inert = sheet;
    if (sheet) side.current?.focus();
  }, [sheet]);
  // Choosing something in the sheet closes it; so does Escape, or the screen getting wide.
  useEffect(() => { setSheet(false); setOpen(false); setAway(false); }, [page.url]);
  // On a phone the bottom menu steps aside while the page is read downwards and comes back
  // on the way up. It always shows at the top and the end of a page, on a new page, when
  // the keyboard closes and when something in it has the keyboard's focus.
  useEffect(() => {
    const phone = matchMedia("(max-width: 760px)");
    let last = Math.max(0, window.scrollY), turned = last, down = false;
    const onScroll = () => {
      // iPhone's bounce reports places past either end: keep to the page itself.
      const end = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      const y = Math.min(end, Math.max(0, window.scrollY));
      if (!phone.matches || root.classList.contains("sheet-open")) { last = turned = y; return; }
      if (y !== last && (y > last) !== down) { down = y > last; turned = last; }
      last = y;
      if (y <= 8 || y >= end - 8) setAway(false);
      else if (down && y - turned > 24) setAway(true);
      else if (!down && turned - y > 12) setAway(false);
    };
    const show = () => setAway(false);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.visualViewport?.addEventListener("resize", show);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.visualViewport?.removeEventListener("resize", show);
    };
  }, []);
  // The account menu closes on a click anywhere else, and on Escape (focus back on its button).
  useEffect(() => {
    if (!open) return;
    const onDown = (ev: PointerEvent) => { if (!account.current?.contains(ev.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", onDown);
    // Where the menu takes room (the phone's sheet), keep the name where the finger is.
    accountButton.current?.scrollIntoView({ block: "end" });
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape") return;
      if (open) { setOpen(false); accountButton.current?.focus(); } else close();
    };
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
  const unread = useUnread();
  const waiting = ["overlaps", "people", "drafts"].some((k) => by(k)?.count);
  const todo = by("todo"), plans = by("plans"), dashboard = by("dashboard");

  return (
    <>
      <a className="skip" href="#main">{t("Skip to content")}</a>
      <header className="phonebar">
        <a className="brand" href="/"><Mark />{shared.site.name}</a>
        <a href="/profile/" aria-label={t("Your profile")}><Avatar user={user} /></a>
      </header>

      <aside className="sidebar" id="sidebar" aria-label={t("Menu")} tabIndex={-1} ref={side}>
        <div className="side-head">
          <a className="brand" href="/" aria-label={shared.site.name}>
            <Mark /><span className="word">{shared.site.name}</span>
          </a>
          <button type="button" className="side-toggle" aria-controls="sidebar" aria-expanded={!small}
            aria-label={small ? t("Expand menu") : t("Collapse menu")} onClick={fold}><Icon name="panel" /></button>
          <button type="button" className="sheet-close" aria-label={t("Close menu")} onClick={close}><Icon name="close" /></button>
        </div>
        {user.assistant ? (
          <div className="side-vee">
            <button type="button" className="vee-open" data-tip={t("Ask Vee")} onClick={openVee}>
              <Globe /><span className="label">{t("Ask Vee")}</span>{unread && <span className="notice"><span className="sr">{t("something new")}</span></span>}
            </button>
            <a className="button add" href="/stays/new/" data-tip={t("Add a stay")} aria-label={t("Add a stay")} title={small ? undefined : t("Add a stay")}><Icon name="plus" /></a>
          </div>
        ) : <a className="button add" href="/stays/new/" data-tip={t("Add a stay")}><Icon name="plus" /><span className="label">{t("Add a stay")}</span></a>}
        <nav className="side-nav" aria-label={t("Main")}>
          {nav.items.map((i) => (
            <a key={i.key} href={i.url} data-tip={i.label} aria-current={current(i)} className={i.starts ? "starts" : undefined}>
              <Icon name={i.icon} />
              <span className="label">{i.label}{i.count > 0 && (i.key !== "assistant" || unread) && <> <span className="badge" title={i.count_title}>{i.count}</span></>}</span>
            </a>
          ))}
          <a className="sheet-only starts" href="/profile/#menu"><Icon name="plus" /><span className="label">{t("More for your menu")}</span></a>
        </nav>
        <div className="side-foot">
          <div className={open ? "account open" : "account"} ref={account}>
            {/* Everything about you and this device, behind your name: the menu above stays short. */}
            <div className="account-menu" id="account-menu" role="group" aria-label={t("Your account")} hidden={!open}>
              <a href="/profile/" aria-current={nav.page === "profile" ? "page" : undefined}>
                <Icon name="people" /><span className="label">{t("Profile and settings")}</span>
              </a>
              <LanguagePicker />
              <button type="button" onClick={toggleTheme}>
                <Icon name="page" className="when-light" /><Icon name="moon" className="when-sepia" /><Icon name="sun" className="when-dark" />
                <span className="label"><span className="when-light">{t("Sepia mode")}</span><span className="when-sepia">{t("Dark mode")}</span><span className="when-dark">{t("Light mode")}</span></span>
              </button>
              {user.office && <a href="/office/" aria-current={page.url.startsWith("/office") || page.url.startsWith("/business") ? "page" : undefined}><Icon name="inbox" /><span className="label">Back office</span></a>}
              {user.staff && <a href="/admin/"><Icon name="shield" /><span className="label">{t("Admin")}</span></a>}
              <Form action="/accounts/logout/" native>
                <button type="submit"><Icon name="out" /><span className="label">{t("Sign out")}</span></button>
              </Form>
            </div>
            <button type="button" className="account-button" ref={accountButton} aria-expanded={open} aria-controls="account-menu"
              data-tip={user.name} onClick={() => setOpen(!open)}>
              <Avatar user={user} aria-hidden="true" />
              <span className="label">{user.name}<small>{t("Account, language and more")}</small></span>
              <Icon name="chevron" className="account-arrow" />
            </button>
          </div>
        </div>
      </aside>
      <div className="scrim" onClick={close} />

      <nav className={away && !sheet ? "tabbar away" : "tabbar"} aria-label={t("Quick menu")} inert={sheet} onFocus={() => setAway(false)}>
        {dashboard && <a href={dashboard.url} aria-current={current(dashboard)}><Icon name="home" />{t("Home")}</a>}
        {plans && <a href={plans.url} aria-current={current(plans)}><Icon name="timeline" />{t("Plans")}{plans.count > 0 && <span className="notice"><span className="sr">{t("something new")}</span></span>}</a>}
        {user.adds_with_vee ? (
          <a className="tab-vee" href="/assistant/?add=1" aria-label={t("Ask or add with Vee")} onClick={(ev) => {
            // Already there: to the box, and not the same page once more.
            if (document.getElementById("chat-text")) { ev.preventDefault(); openVee(); } else bringAlong(shared.about ?? null);
          }}>
            <Globe />{unread && <span className="notice"><span className="sr">{t("something new")}</span></span>}
          </a>
        ) : <a className="tab-add" href="/stays/new/" aria-label={t("Add a stay")}><Icon name="plus" /></a>}
        {todo && (
          <a href={todo.url} aria-current={current(todo)}><Icon name="check" />{t("To do")}
            {todo.count > 0 && <span className="notice"><span className="sr"><T text="{count} urgent" count={todo.count} /></span></span>}
          </a>
        )}
        <button type="button" ref={more} aria-controls="sidebar" aria-expanded={sheet} onClick={() => setSheet(true)}>
          <Icon name="menu" />{t("More")}{waiting && <span className="notice"><span className="sr">{t("something new")}</span></span>}
        </button>
      </nav>
    </>
  );
}

/** Choosing a language reloads the page in it; the server remembers it (travel/language.py). */
function LanguagePicker() {
  return (
    <Form action="/language/" native className="language" data-tip={t("Language")}>
      <Icon name="globe" />
      <input type="hidden" name="next" value={here()} />
      <select name="language" aria-label={t("Language")} defaultValue={language()} onChange={(ev) => ev.currentTarget.form!.requestSubmit()}>
        {LANGUAGES.map((l) => <option key={l.code} value={l.code} lang={l.short}>{l.name}</option>)}
      </select>
    </Form>
  );
}

function TopBar() {
  const { site } = useShared();
  return (
    <header className="topbar">
      <a className="brand" href="/" data-native><Mark />{site.name}</a>
      <nav className="nav-public">
        <LanguagePicker />
        <button type="button" className="theme-button" aria-label={t("Switch between light, sepia and dark")} onClick={toggleTheme}>
          <Icon name="page" className="when-light" /><Icon name="moon" className="when-sepia" /><Icon name="sun" className="when-dark" />
        </button>
        {site.billing && <a href="/pricing/">{t("Pricing")}</a>}
        <a href="/accounts/login/">{t("Sign in")}</a>
        {site.signup_open && <a className="button small" href="/accounts/signup/">{t("Sign up")}</a>}
      </nav>
    </header>
  );
}

function Footer() {
  const { site } = useShared();
  return (
    <footer className="site-footer">
      {site.billing && <><a href="/pricing/">{t("Pricing")}</a> · </>}
      <a href="/terms/">{t("Terms")}</a> · <a href="/privacy/">{t("Privacy")}</a> ·{" "}
      {site.billing && <><a href="/refunds/">{t("Refunds")}</a> · </>}
      <a href="/contact/">{t("Contact")}</a>
    </footer>
  );
}
