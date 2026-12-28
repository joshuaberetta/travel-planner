import { type ReactNode, useEffect, useRef, useState } from "react";
import LinesDemo from "./LinesDemo";
import SeasonDemo from "./SeasonDemo";
import { Logo } from "../logo";

/** Added to the address of every picture and the video. They keep their names when retaken, and browsers
    and caches hold on to them for a long time: raise this whenever site/img is retaken. */
const SHOTS = "?v=9";
import { LANGUAGES, language, T, t } from "../i18n";

const APP = "https://app.vagemo.com";

const info = () => LANGUAGES.find((l) => l.code === language())!;
/** From a translated page (/fr/) up to the folder the pictures are in. */
const up = () => (language() === "en-gb" ? "" : "../");
/** Opens the app in this page's language. */
const query = () => (language() === "en-gb" ? "" : `?lang=${info().short}`);

/* The source and campaign named in the address someone arrived by (?utm_source=…), passed
   along with a form so the waiting list can say which announcements worked. */
function Tag() {
  const [tag, setTag] = useState({ source: "", campaign: "" });
  useEffect(() => {
    const q = new URLSearchParams(location.search);
    setTag({ source: q.get("utm_source") ?? "", campaign: q.get("utm_campaign") ?? "" });
  }, []);
  return tag.source ? <><input type="hidden" name="utm_source" value={tag.source} /><input type="hidden" name="utm_campaign" value={tag.campaign} /></> : null;
}
const home = (short: string) => (short === "en" ? "/" : `/${short}/`);

function Languages() {
  return (
    <p className="languages" aria-label={t("Language")} role="group">
      {LANGUAGES.map((l) => (
        <a key={l.code} href={home(l.short)} lang={l.short} hrefLang={l.short} aria-current={l.code === language() ? "true" : undefined}>{l.name}</a>
      ))}
    </p>
  );
}

/** Play each animation once, when it comes into view (site.css, "Motion"). */
function useReveal() {
  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const seen = new IntersectionObserver(
      (entries) => {
        for (const e of entries)
          if (e.isIntersecting) {
            e.target.classList.add("in");
            seen.unobserve(e.target);
          }
      },
      { threshold: 0.2 },
    );
    const marks = ".stay, .found, .chat > *, .lead-shot, .pair > :has(img), .lines";
    for (const el of document.querySelectorAll(marks)) seen.observe(el);
    return () => seen.disconnect();
  }, []);
}

function Header() {
  const top = useRef<HTMLElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onScroll = () => top.current?.classList.toggle("scrolled", scrollY > 8);
    addEventListener("scroll", onScroll, { passive: true });
    return () => removeEventListener("scroll", onScroll);
  }, []);
  const close = (e: React.MouseEvent) => {
    const el = menu.current;
    if ((e.target as Element).closest("a") && el?.matches(":popover-open")) el.hidePopover();
  };
  return (
    <header className="top" ref={top}>
      <nav className="bar" aria-label={t("Main")}>
        <a className="brand" href={home(info().short)}><Logo />Vagemo</a>
        <div className="menu" id="menu" popover="auto" ref={menu} onClick={close}>
          <a href="#legwork">{t("What it does")}</a>
          <a href="#assistant">{t("With your AI")}</a>
          <a href="#features">{t("Your plans")}</a>
          <a href="#explore">{t("Deciding")}</a>
          <a href="#together">{t("With friends")}</a>
          <a href="#pricing">{t("Pricing")}</a>
          <a href="#teams">{t("For teams")}</a>
          <a className="button join-link" href="#join">{t("Join the waiting list")}</a>
        </div>
        <a className="button signin" href={`${APP}/${query()}`}>{t("Sign in")}</a>
        <button className="burger" type="button" popoverTarget="menu" aria-label={t("Menu")}><i /></button>
      </nav>
    </header>
  );
}

function Shot({ name, alt, size, phone, lazy = true }: { name: string; alt: string; size: [number, number]; phone: [number, number]; lazy?: boolean }) {
  return (
    <picture>
      <source media="(max-width: 760px)" srcSet={`${up()}img/${name}-phone.webp${SHOTS}`} width={phone[0]} height={phone[1]} />
      <img src={`${up()}img/${name}.webp${SHOTS}`} width={size[0]} height={size[1]} loading={lazy ? "lazy" : undefined} alt={alt} />
    </picture>
  );
}

/* A slide shows a screenshot (name, alt, size, phone) or, with `show`, something drawn in the page. */
interface Slide { name: string; tab: string; title: string; body: ReactNode; alt?: string; size?: [number, number]; phone?: [number, number]; bare?: boolean; show?: ReactNode }

/* Several screens of one part of the app in the space of one: a row of names,
   and the slides side by side to swipe through. It scrolls by itself, so it
   works before (and without) the script; the script only follows along. */
function Tour({ label, slides }: { label: string; slides: Slide[] }) {
  const track = useRef<HTMLDivElement>(null);
  const names = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState(0);
  // How far along each slide starts: negative when the page reads right to left.
  const starts = () => {
    const all = [...(track.current?.children ?? [])] as HTMLElement[];
    return all.map((el) => el.offsetLeft - all[0].offsetLeft);
  };
  const go = (i: number) => {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    track.current?.scrollTo({ left: starts()[i], behavior: calm ? "auto" : "smooth" });
  };
  const follow = () => {
    const here = track.current!.scrollLeft;
    const gaps = starts().map((x) => Math.abs(x - here));
    setAt(gaps.indexOf(Math.min(...gaps)));
  };
  useEffect(() => {
    // Keep the current name in view in its own row, without moving the page.
    const row = names.current, name = row?.children[at] as HTMLElement | undefined;
    if (row && name) row.scrollTo({ left: name.offsetLeft - (row.clientWidth - name.offsetWidth) / 2, behavior: "smooth" });
  }, [at]);
  return (
    <div className="tour" role="group" aria-roledescription="carousel" aria-label={label}>
      <div className="tour-names" ref={names}>
        {slides.map((s, i) => (
          <button key={s.name} type="button" aria-current={i === at ? "true" : undefined} onClick={() => go(i)}>{s.tab}</button>
        ))}
      </div>
      <div className="tour-track" ref={track} onScroll={follow} tabIndex={0}>
        {slides.map((s, i) => (
          <div key={s.name} className="tour-slide" role="group" aria-roledescription="slide" aria-label={`${i + 1} / ${slides.length}: ${s.tab}`}>
            <div className="tour-text"><h3>{s.title}</h3>{s.body}</div>
            {s.show ? <div className="tour-shot drawn">{s.show}</div>
              : <div className={s.bare ? "tour-shot" : "tour-shot shot"}><Shot name={s.name} size={s.size!} phone={s.phone!} alt={s.alt!} /></div>}
          </div>
        ))}
      </div>
      <div className="tour-steps">
        <button type="button" onClick={() => go(at - 1)} disabled={at === 0} aria-label={t("Previous")}><i /></button>
        <span aria-hidden="true" dir="ltr">{at + 1} / {slides.length}</span>
        <button type="button" onClick={() => go(at + 1)} disabled={at === slides.length - 1} aria-label={t("Next")}><i /></button>
      </div>
    </div>
  );
}

/** A title typed out as on a typewriter, once, when the page opens. The whole text is in the page from the
    start (for search engines, screen readers and anyone without scripts); what is still to come keeps its
    place, unseen, so nothing moves. Not for people who ask for less motion, nor for Arabic, whose letters
    change shape as they join. */
function Typed({ text }: { text: string }) {
  const [shown, setShown] = useState<number | null>(null);
  useEffect(() => {
    if (document.documentElement.dir === "rtl" || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let n = 0, timer = 0;
    const key = () => {
      setShown(n);
      if (n >= text.length) return;
      // A typist's rhythm: uneven, with a breath after each word.
      const wait = text[n] === " " ? 150 : 35 + Math.random() * 60;
      n += 1;
      timer = window.setTimeout(key, wait);
    };
    timer = window.setTimeout(key, 250);
    return () => clearTimeout(timer);
  }, [text]);
  if (shown === null) return <span className="typed waiting">{text}</span>;
  return (
    <span className="typed" aria-hidden="true">
      {text.slice(0, shown)}<i className={shown >= text.length ? "caret done" : "caret"} /><span className="rest">{text.slice(shown)}</span>
    </span>
  );
}

function Hero() {
  const trips = [
    ["personal", t("Lisbon"), t("8 Jan to 12 Feb"), "ok", t("Ready to confirm"), t("Your flight, ready to add"), t("Taken from the booking email, with times and reference.")],
    ["joint", t("Marrakesh"), t("4 to 18 Mar"), "", t("Do by 3 Jan"), t("Renew your passport"), t("It runs out less than six months after this trip.")],
    ["work", t("London"), t("3 to 9 May"), "", t("Do before you fly"), t("Apply for a UK ETA"), t("Your passport needs this permit. Source: GOV.UK")],
    ["work", t("Athens"), t("30 May to 5 Jun"), "", t("Still open"), t("Nowhere to stay yet"), t("And Tomas is in town from 1 June.")],
  ];
  return (
    <div className="hero-band">
      <div className="hero">
        <h1 aria-label={t("The travel planner that does the legwork")}><Typed text={t("The travel planner that does the legwork")} /></h1>
        <p>{t("Vagemo is your AI travel concierge. Say where you're going, and it looks up the entry rules, checks your documents, sorts your bookings and tells you what to do, and by when. Your whole travelling life sits in one place: where you've been, where you're going, and what you haven't decided yet.")}</p>
        <div className="go"><a className="button" href="#join">{t("Join the waiting list")}</a> <a className="arrow" href="#invited">{t("I have an invite")}</a></div>
      </div>
      <div className="desk">
        <p className="ask"><T text="<b>You add</b> four trips" b={<b />} /></p>
        <p className="ask got"><T text="<b>Vagemo comes back with</b> what each one needs" b={<b />} /></p>
        <ul className="trips" tabIndex={0} aria-label={t("Example trips and what each one needs")}>
          {trips.map(([kind, place, dates, tag, due, title, text]) => (
            <li key={place}>
              <div className={`stay ${kind}`}><b>{place}</b> {dates}</div>
              <div className="found"><span className={`tag ${tag}`.trim()}>{due}</span><h2>{title}</h2><p>{text}</p></div>
            </li>
          ))}
        </ul>
      </div>
      <aside className="word" aria-label={t("About the name")}>
        <p>
          <dfn lang="eo">{t("vagemo")}</dfn>
          <span className="say"><T text="vah-GEH-mo <span>/vaˈɡemo/</span>" span={<span lang="eo-fonipa" />} /></span>
          <span className="kind">{t("noun, Esperanto")}</span>
        </p>
        <p><T text="The urge to wander: wanderlust. From <i>vagi</i>, to roam, and <i2>-em-</i2>, an inclination towards." i={<i lang="eo" />} i2={<i lang="eo" />} /></p>
      </aside>
    </div>
  );
}

/* The map playing through a year: a short, silent loop recorded from the app.
   It plays only while on screen, and not at all for people who ask for less motion. */
function Play() {
  const video = useRef<HTMLVideoElement>(null);
  const [paused, setPaused] = useState(true);
  const [still, setStill] = useState(false);
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) { setStill(true); return; }
    const watch = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) v.play().catch(() => {}); else v.pause();
    }, { threshold: 0.35 });
    watch.observe(v);
    return () => watch.disconnect();
  }, []);
  const toggle = () => { const v = video.current; if (v) { if (v.paused) v.play().catch(() => {}); else v.pause(); } };
  return (
    <section className="play tint" id="play">
      <h2>{t("Press play, and watch your year go by")}</h2>
      <p>{t("Every trip you and your friends have planned, on one map. Each person moves from place to place as the dates run forward, and you can see where your paths cross. Behind every stop, Vagemo is already working out what it takes to get there.")}</p>
      <div className="shot play-shot">
        <video ref={video} muted loop playsInline preload="metadata" poster={`${up()}img/play.webp${SHOTS}`} width={1440} height={840}
          onPlay={() => setPaused(false)} onPause={() => setPaused(true)}
          aria-label={t("A world map playing through a year: three people move between their stays along flight paths as the date advances")}>
          <source src={`${up()}img/play.mp4${SHOTS}`} type="video/mp4" />
        </video>
        <button type="button" className="play-toggle" onClick={toggle} aria-pressed={!paused}>
          {paused ? (still ? t("Play the year") : t("Play")) : t("Pause")}
        </button>
      </div>
    </section>
  );
}

/** Line drawings in ink for the questions and promises: a picture to find each one by. */
const DRAWINGS = {
  passport: <><rect x="5" y="3" width="14" height="18" rx="2" /><circle cx="12" cy="10" r="3" /><path d="M9 16.5h6" /></>,
  papers: <><path d="M7 3h7l4 4v14H7z" /><path d="M14 3v4h4M9.5 14l2 2 3.5-4" /></>,
  ticket: <><path d="M3 8a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4z" /><path d="M14 6v2M14 11v2M14 16v2" /></>,
  bell: <><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z" /><path d="M10 20a2 2 0 0 0 4 0M12 3v2" /></>,
  pin: <><path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z" /><circle cx="12" cy="10" r="2.3" /></>,
  people: <><circle cx="9" cy="8" r="3" /><path d="M3 20a6 6 0 0 1 12 0" /><circle cx="17" cy="9" r="2.3" /><path d="M16 14.2a5 5 0 0 1 5 5.3" /></>,
  scales: <><path d="M12 4v16M7 20h10M5 7h14" /><path d="M5 7l-2.5 6a2.7 2.7 0 0 0 5 0zM19 7l-2.5 6a2.7 2.7 0 0 0 5 0z" /></>,
  check: <><path d="M12 3l7 3v5c0 5-3 8.5-7 10-4-1.5-7-5-7-10V6z" /><path d="M9 12l2.2 2.2L15 10" /></>,
  back: <><path d="M4 12a8 8 0 1 0 2.6-5.9" /><path d="M4 4.5V9h4.5M12 8v4.5l3 1.8" /></>,
};

function Drawing({ of }: { of: keyof typeof DRAWINGS }) {
  return <svg className="drawing" viewBox="0 0 24 24" aria-hidden="true">{DRAWINGS[of]}</svg>;
}

function Legwork() {
  const asks: [keyof typeof DRAWINGS, string, string][] = [
    ["passport", t("Do I need a visa?"), t("It looks up entry rules for your passports, how long you can stay and when to apply, and links the official source.")],
    ["papers", t("Are my documents in order?"), t("It checks your passport's expiry date and your Schengen days against every stay you've planned.")],
    ["ticket", t("Where did that booking go?"), t("Your AI assistant can turn a confirmation email into a draft booking, matched to the right trip. You check it and confirm.")],
    ["bell", t("What have I forgotten?"), t("It points out trips with nowhere to stay, plans that clash and work expenses you haven't claimed.")],
    ["pin", t("What should I know when I land?"), t("It gathers notes on money, SIM cards, plugs, getting around and which neighbourhoods suit a longer stay.")],
    ["people", t("Who do I know there?"), t("It reminds you to write to friends who live nearby, and tells you when someone you follow will be in town.")],
  ];
  return (
    <section id="legwork">
      <h2>{t("The fiddly part of travel, taken care of")}</h2>
      <p>{t("Choosing where to go is the fun bit. Vagemo works on the rest: the small questions that take an evening of searching, and the ones you only think of at the airport.")}</p>
      <dl className="asks">
        {asks.map(([of, q, a]) => <div key={q}><Drawing of={of} /><dt>{q}</dt><dd>{a}</dd></div>)}
      </dl>
      <div className="pair flip">
        <div>
          <h3>{t("It tells you before it's a problem")}</h3>
          <p>{t("Everything lands on one to-do list, most urgent first, with a date to act by. Urgent items are emailed straight away and the rest come in a weekly round-up. Always confirm entry rules with the official source.")}</p>
        </div>
        <div><Shot name="todo" size={[1376, 442]} phone={[716, 870]} alt={t("A to-do item warning that a passport may expire too soon for a stay in Marrakesh")} /></div>
      </div>
    </section>
  );
}

/** Assistants that let you add an app of your own choosing (checked December 2026). */
const ASSISTANTS = ["ChatGPT", "Claude", "Grok", "Le Chat"];

/* The three ways AI works with your plans, in the space of one: the assistant
   built in, the one you already use, and a board where agents hand over. */
function Assistant() {
  const cards: [string, string, string, string, string?][] = [
    ["ask", t("Needs you"), t("Ryokan in Kyoto: garden room or river room?"), t("From the concierge · waiting on you"), t("Both are free for 4 to 6 April. The river room is €40 more a night.")],
    ["held", t("Picked up"), t("Book the Tokyo to Kyoto train, 4 April, morning"), t("From your assistant · the concierge has it")],
    ["done", t("Done"), t("Airport transfer on arrival"), t("Booked by the concierge · marked done")],
  ];
  const slides: Slide[] = [
    {
      name: "built-in", tab: t("Built in"), title: t("An assistant that already knows your plans"),
      body: (
        <>
          <p className="eyebrow">{t("Built in · part of Plus and Max")}</p>
          <p>{t("Ask where you are in February, who is nearby, or what is left to sort out before a trip. Ask for a change and it makes it: a stay, an event, a booking. It works from your own plans, so there is nothing to paste in.")}</p>
          <ul>
            <li>{t("It sits at the bottom of every page. Minimise it and carry on; it keeps its place.")}</li>
            <li>{t("In a group trip, anyone can call it in the feed. It adds tasks and ideas; changes to the route wait for someone to approve.")}</li>
            <li>{t("Everything it changes has an Undo under the answer. It never books, pays or writes to anyone for you.")}</li>
          </ul>
        </>
      ),
      show: (
        <div className="askdemo" role="group" aria-label={t("Example of the assistant docked on a page")}>
          <p className="askdemo-head"><b>{t("Spring in Portugal")}</b><span aria-hidden="true">＋ ⤢ – ×</span></p>
          <p className="asked">{t("Where am I in February, and who is nearby?")}</p>
          <p className="said">{t("You are in Lisbon until 12 February, then Porto until the 19th. Tomas is in Lisbon from the 3rd to the 10th, so you overlap for a week.")}</p>
          <p className="asked">{t("Add a weekend in Coimbra after this.")}<span className="chip">{t("Porto, 12 – 19 Feb")}</span></p>
          <p className="said">{t("Done. Coimbra, 19 to 21 February, right after Porto.")}<span className="made"><span>{t("Added: Coimbra")}</span><u>{t("Undo")}</u></span></p>
          <p className="askdemo-box"><span>＋</span><span>{t("Ask about your plans…")}</span><b>{t("Send")}</b></p>
        </div>
      ),
    },
    {
      name: "your-own", tab: t("Your own AI"), title: t("Plan a trip by talking about it"),
      body: (
        <>
          <p>{t("Connect the AI assistant you already use, and it works directly in your Vagemo plans. Ask a question, paste in an itinerary or tell it what changed.")}</p>
          <p className="works" role="group" aria-label={t("Assistants Vagemo works with")}>
            <span>{t("Works with")}</span>
            {ASSISTANTS.map((name) => <b key={name}>{name}</b>)}
            <span>{t("and others")}</span>
          </p>
          <ul>
            <li>{t("Bookings it reads from your emails wait as drafts until you confirm them.")}</li>
            <li>{t("Changes it makes to your stays are logged, and you can undo them.")}</li>
            <li>{t("Vagemo never books, pays or applies for anything. That step is always yours.")}</li>
          </ul>
          <p className="muted small">{t("Connecting your own assistant is part of every plan, the free one included.")}</p>
        </>
      ),
      show: (
        <div className="chat" role="group" aria-label={t("Example conversation with an AI assistant")}>
          <p className="me">{t("I'm going to Marrakesh with Tomas, 4 to 18 March. What do I need to sort out?")}</p>
          <div className="ai">
            <p>{t("I've added it to your timeline, with Tomas. You don't need a visa for a stay this short on your Dutch passport. Two things to sort out:")}</p>
            <ol>
              <li><T text="<b>Your passport.</b> It expires on 1 September, which may be too soon. Start renewing by 3 January." b={<b />} /></li>
              <li><T text="<b>Somewhere to stay.</b> Nothing is booked yet." b={<b />} /></li>
            </ol>
          </div>
          <p className="me">{t("Put the passport on my list. Here's the flight confirmation.")}</p>
          <div className="ai"><p>{t("Done. The flight is in your drafts, ready for you to confirm.")}</p></div>
        </div>
      ),
    },
    {
      name: "handoff", tab: t("Handoff boards"), title: t("Let your agents hand over to each other"),
      body: (
        <>
          <p>{t("Use an AI assistant to plan and a concierge service to book? Give them a handoff board. Your assistant writes what needs booking; the concierge picks it up, asks what it needs to, and marks it done. Nobody copies messages from one app to another.")}</p>
          <ul>
            <li>{t("Your assistant uses the connector. The concierge gets a private link that needs no account, and that you can replace or switch off at any time.")}</li>
            <li>{t("Each card says who it's waiting on, so a question for you never sits unseen.")}</li>
            <li>{t("A board never approves a payment. That stays between you and whoever is booking.")}</li>
          </ul>
        </>
      ),
      show: (
        <div className="board" role="group" aria-label={t("Example of a handoff board")}>
          <p className="board-head"><b>{t("Japan in April")}</b><span>{t("Handoff board")}</span></p>
          <p className="board-sides"><span>{t("Your assistant")}</span><i aria-hidden="true">⇄</i><span>{t("Your concierge")}</span></p>
          <ul>
            {cards.map(([kind, status, title, meta, note]) => (
              <li key={title} className={kind}>
                <span className="pill">{status}</span>
                <b>{title}</b>
                {note && <p className="said">{note}</p>}
                <span className="meta">{meta}</span>
              </li>
            ))}
          </ul>
        </div>
      ),
    },
    {
      name: "threads", tab: t("Open threads"), title: t("See every place your concierge asked"),
      body: (
        <>
          <p>{t("A concierge asks five car firms, three restaurants and two hotels, across two trips, in one long chat. Vagemo keeps each place asked as its own branch: who answered, what they quoted, who has gone quiet.")}</p>
          <ul>
            <li>{t("Branches that go nowhere are cut short and folded away, with the reason kept.")}</li>
            <li>{t("Choose one and the rest are dropped. It joins your plan as a draft booking for you to confirm.")}</li>
            <li>{t("Plans changed, or you booked it yourself? One tap closes the lot.")}</li>
          </ul>
        </>
      ),
      show: (
        <div className="board branches" role="group" aria-label={t("Example of open threads for one booking")}>
          <p className="board-head"><b>{t("A car in Faro")}</b><span>{t("4 – 7 May")}</span></p>
          <p className="board-sides"><span>{t("5 asked")}</span><span>{t("2 in play")}</span><span>{t("3 dropped")}</span></p>
          <ol>
            <li className="taken"><b>Sol Cars</b><span className="pill">{t("Chosen")}</span><span className="sum">€180</span><span className="meta">{t("3 days, full cover · held until Friday")}</span></li>
            <li className="live"><b>Ria Rent</b><span className="pill">{t("Quoted")}</span><span className="sum">€165</span><span className="meta">{t("3 days, excess €900")}</span></li>
            <li className="cut"><b>Faro Wheels</b><span className="pill">{t("No answer")}</span><span className="meta">{t("Asked by text three days ago")}</span></li>
            <li className="cut"><b>Algarve Auto</b><span className="pill">{t("Full")}</span></li>
            <li className="cut"><b>Costa Drive</b><span className="pill">{t("Dropped")}</span><span className="sum">€140</span><span className="meta">{t("Manual only")}</span></li>
          </ol>
          <p className="branch-end">{t("Joins your plan as a draft booking")}</p>
        </div>
      ),
    },
  ];
  return (
    <section className="with-ai tint" id="assistant">
      <h2>{t("AI that works inside your plans")}</h2>
      <p className="lede">{t("Four ways to hand over the legwork: the assistant built into Vagemo, the AI you already use, a board where your agents pass work to each other, and a view of every thread they have open.")}</p>
      <Tour label={t("AI in Vagemo")} slides={slides} />
    </section>
  );
}

function Features() {
  const slides: Slide[] = [
    { name: "timeline", tab: t("Timeline"), title: t("Everyone's year, side by side"), size: [2320, 690], phone: [780, 1400],
      body: <p>{t("Stays are cards from month to month, with flights between them. The days you and a friend are in the same place are marked, so you see them without looking.")}</p>,
      alt: t("The timeline in Vagemo: three people's stays as cards from January to April, with flights between them and the days they are in the same place marked in pink") },
    { name: "map", tab: t("Map"), title: t("The whole year on a map"), size: [2320, 1736], phone: [780, 1296],
      body: <p>{t("See where everyone is headed. Flight paths join each person's stays in date order, and dotted ones lead to plans that aren't firm yet. On a phone the map fills the screen, with your stays in a strip to swipe through.")}</p>,
      alt: t("A world map with pins and flight paths for three people's stays") },
    { name: "lines", tab: t("Travel lines"), title: t("Travel lines"), size: [2320, 898], phone: [780, 1400],
      body: <p>{t("A new way to read a year: every person is a line, every place a station. Lines run together when you're in the same place, and split where a choice is still open.")}</p>,
      alt: t("Travel lines for three people: coloured lines through stations, meeting where stays overlap and branching for an undecided summer") },
    { name: "trip", tab: t("Trips"), title: t("Bookings and budgets with the trip"), size: [1440, 1135], phone: [780, 1443],
      body: <p>{t("Group stays into a trip and keep its flights, trains, lodging and spending together, in any currency. Share a cost and see who owes whom.")}</p>,
      alt: t("A trip's flight, flat and train bookings, with its budget and spending") },
    { name: "stay-limit", tab: t("Stay limits"), title: t("Don't overstay by accident"), size: [1456, 742], phone: [716, 1092], bare: true,
      body: <p>{t("Enter the last legal day from your passport stamp or visa, for you and whoever travels with you. Vagemo reminds you before it, warns when a stay or a booked flight runs past it, and counts rolling limits such as 90 days in any 180 across your stays. Without that day it says “not checked”, never “fine”.")}</p>,
      alt: t("A stay's page with the last legal day entered, the days left, and the form to change or extend it") },
  ];
  return (
    <section id="features">
      <h2>{t("Your year, the way you'd draw it")}</h2>
      <p>{t("This is what the AI works from, and it's a good planner in its own right. Plans don't have to be finished to go in: dates can be exact, approximate or just a month, and a stay can be confirmed, tentative or only an idea. See them as a timeline, on a map, or as travel lines.")}</p>
      <Tour label={t("Screenshots of your plans")} slides={slides} />
      <p className="feed">{t("Vagemo also feeds your calendar: subscribe from Google Calendar, Apple Calendar or Outlook with a private link.")}</p>
    </section>
  );
}

function Where() {
  return (
    <section id="where">
      <h2>{t("Free in August and no idea where to go?")}</h2>
      <p>{t("Start with when. Vagemo keeps a season bank: for places around the world, what each month is really like. Give it a gap in your year and it suggests where to spend it.")}</p>
      <SeasonDemo />
      <div className="pair">
        <div>
          <h3>{t("The right place at the right time")}</h3>
          <ul className="ticks">
            <li><T text="<b>Matched to you</b>: it reads what you like, and can keep to places that are quiet, easy on the budget or new to you." b={<b />} /></li>
            <li><T text="<b>Straight into your plans</b>: pick a few and they become options to compare, side by side." b={<b />} /></li>
          </ul>
          <p className="muted small">{t("The bank starts from our own notes, and an AI researcher checks each place against tourist boards, weather records and travel guides, with links to what it read. The same bank feeds a weekly email: three places at their best in the weeks ahead.")}</p>
        </div>
        <div className="shot"><Shot name="ideas" size={[1640, 1520]} phone={[780, 1400]} alt={t("Where next: suggested places for March and April, each with why it suits those months, what is on, and a strip showing its whole year")} /></div>
      </div>
    </section>
  );
}

function On() {
  return (
    <section className="tint" id="whats-on">
      <h2>{t("Find out what's on before you land")}</h2>
      <p>{t("A concert, a street festival, the Saturday market: the things you usually hear about the day after. Vagemo looks them up for the places in your plans, for the days you're there.")}</p>
      <div className="pair">
        <div>
          <ul className="ticks">
            <li><T text="<b>Looked up for you</b>: an AI researcher reads the city's calendars and venues, and links each event to where it found it. It looks again as your trip gets close." b={<b />} /></li>
            <li><T text="<b>Your kind of thing first</b>: say you like music, food or the outdoors, and those lead. The best few are on your dashboard and in the email the day before you travel." b={<b />} /></li>
            <li><T text="<b>Meet people there</b>: host a meetup, coffee on Saturday or a climb after work, and anyone in town can say they're in. Or keep it to friends." b={<b />} /></li>
          </ul>
          <p className="muted small">{t("Know of something? Add it with a link, and everyone heading there sees it.")}</p>
        </div>
        <div className="shot"><Shot name="whats-on" size={[1640, 1520]} phone={[780, 1400]} alt={t("What's on in Lisbon during a stay: a fado night, a jazz series, a sunrise walk and a food week, each with its day, place and price, and a meetup for coffee by the river")} /></div>
      </div>
    </section>
  );
}

function Someday() {
  const slides: Slide[] = [
    { name: "bucket", tab: t("Bucket list"), title: t("The trips you keep talking about"), size: [1640, 1520], phone: [780, 1400], alt: t("A bucket list of four adventures, each with its place, the months that suit it, who would join and the dates there is room for it"),
      body: <>
          <p>{t("Keep the adventures you'd like to make someday, before there are any dates: a place, the months that suit, about how long. A motorbike through the Sahara, Japan for the cherry blossom.")}</p>
          <p>{t("Each one shows where it could fit in the year you've already planned: an open stretch between two stays, long enough, at the right time of year.")}</p>
      </> },
    { name: "bucket-map", tab: t("On the map"), title: t("See where they all are"), size: [1640, 1520], phone: [780, 1400], alt: t("A world map with a pin on each adventure that has a place, yours and your friends', and the countries filled in"),
      body: <>
          <p>{t("Give an adventure a country, a region or a city and it goes on the map, next to the ones your friends opened. The loose ideas, a bikepacking trip somewhere, stay on the list until they find a place.")}</p>
      </> },
    { name: "bucket-who", tab: t("Who's in"), title: t("Find out who'd come"), size: [1640, 1520], phone: [780, 1400], alt: t("One adventure, a motorbike trip through the Sahara, with the two friends who said they would join"),
      body: <>
          <p>{t("Open an adventure to friends, or ask one person along. They say they'd join with one tap, and add a line if they like: “not before June”. Their own bucket lists show up next to yours.")}</p>
          <p className="muted small">{t("Private until you open it. Friends see the adventure and who would join, never your plans.")}</p>
      </> },
    { name: "bucket-ask", tab: t("Ask for ideas"), title: t("Start from a sentence"), size: [1640, 1520], phone: [780, 1400], alt: t("Someone asks for a motorbike trip of two weeks on about $3,000 and gets three adventures to add to their bucket list, each with a place, months, length and rough budget"),
      body: <>
          <p>{t("Tell the assistant what you're dreaming about, as loosely as you like: “a motorbike trip somewhere, two weeks, about $3,000”. It suggests a few adventures; add the ones you like.")}</p>
          <p>{t("Then it looks into each one: the best months, what it costs, who rents or runs what, the paperwork, with sources.")}</p>
          <p className="muted small">{t("The bucket list is free, and so is research your own AI assistant does for you. Ideas and research done by Vagemo are part of the paid plans, within a monthly allowance.")}</p>
      </> },
    { name: "bucket-plan", tab: t("Make it a trip"), title: t("From someday to a date"), size: [1640, 1520], phone: [780, 1400], alt: t("The open stretches in a year where an adventure could fit, and a form to turn it into a group trip with the friends who would join"),
      body: <>
          <p>{t("When it firms up, pick one of the open stretches and the adventure becomes a trip, with a first stay on your timeline. Make it a group trip and everyone who said they'd join is invited.")}</p>
          <p className="muted small">{t("From there it's planned like any other trip: route, tasks, bookings and shared costs.")}</p>
      </> },
  ];
  return (
    <section id="someday">
      <h2>{t("Not every trip has a date yet")}</h2>
      <p>{t("Most trips start as “one day we should…”. Vagemo has a place for those too, right next to the year you've already planned, so the good ideas don't stay ideas.")}</p>
      <Tour label={t("Screenshots of the bucket list")} slides={slides} />
    </section>
  );
}

function Explore() {
  return (
    <section className="tint" id="explore">
      <h2>{t("Not decided yet? Try out each version of the year")}</h2>
      <p>{t("June and July are open: Italy, Spain, or Colombia? Keep them as options instead of cluttering your plans. Each one branches off your line and joins it again at the next thing that's fixed, so you can see the whole year as if you had chosen it.")}</p>
      <LinesDemo />
      <div className="trio">
        <div><Drawing of="scales" /><h3>{t("Compared on what matters to you")}</h3><p>{t("Say what counts, from must have to skip: getting around without a car, hiking nearby, easy remote work. Options are set side by side on each, in words, with no made-up scores.")}</p></div>
        <div><Drawing of="check" /><h3>{t("Checked before you choose")}</h3><p>{t("Each option is counted as if it were real: nights, distance, Schengen days, clashes, and which friends you'd meet. The best order of stops is worked out for you.")}</p></div>
        <div><Drawing of="back" /><h3>{t("Nothing is lost")}</h3><p>{t("Choose one and it becomes normal stays. The others are set aside and can be brought back, and every version of the plan is kept, so you can look back or restore one.")}</p></div>
      </div>
    </section>
  );
}

function Together() {
  const slides: Slide[] = [
    { name: "overlaps", tab: t("Overlaps"), title: t("Overlaps, found for you"), size: [1376, 652], phone: [716, 732], bare: true, alt: t("Two overlaps with Tomas: in January and February in Lisbon, and in June in Athens"),
      body: <>
          <p>{t("When you and someone you follow will be in the same place, or near enough, Vagemo lists the dates and can email you. You choose how near counts, and whether to hear straight away or weekly.")}</p>
      </> },
    { name: "group", tab: t("Group trips"), title: t("Plan a trip together"), size: [1640, 1520], phone: [780, 1400], alt: t("A group trip to Morocco: three members, the route on a map with its stops in order, and tabs for tasks, ideas, bookings and the feed"),
      body: <>
          <p>{t("Turn a trip into a group trip and invite the others. Everyone sees the same route, and each person can join for all of it or only a part.")}</p>
          <ul className="ticks">
            <li><T text="<b>Tasks</b> with a name and a date, which show up on that person's own to-do list." b={<b />} /></li>
            <li><T text="<b>Ideas and votes</b>, so the group can settle where to go next." b={<b />} /></li>
            <li><T text="<b>Bookings</b> shared with the group, and who still has no flight or bed." b={<b />} /></li>
            <li><T text="<b>Shared costs</b>, split fairly, with who owes whom." b={<b />} /></li>
            <li><T text="<b>Budgets</b> that stay private unless you share yours." b={<b />} /></li>
            <li><T text="<b>One feed</b> for messages and changes, instead of a chat nobody can find things in." b={<b />} /></li>
          </ul>
          <p className="muted small">{t("Starting a group trip is part of Plus. Joining one is free: invite friends by email or send them a link, and they can make an account from the invitation.")}</p>
      </> },
    { name: "costs", tab: t("Shared costs"), title: t("Split the costs, without the spreadsheet"), size: [1640, 1520], phone: [780, 1400], alt: t("A group trip's shared costs: what was spent, who owes whom in euros and dirhams, the payments to settle up, and the list of costs with each person's part"),
      body: <>
          <p>{t("Add what each person paid, in any currency, and how to share it: equally, by shares, by percentage or by exact amounts. Vagemo keeps the running balance and works out the fewest payments to settle up.")}</p>
          <ul className="ticks">
            <li><T text="<b>Receipts</b>: up to three photos on each cost." b={<b />} /></li>
            <li><T text="<b>Settle up</b>: mark a payment as made and the balance follows." b={<b />} /></li>
            <li><T text="<b>Export</b> to a spreadsheet when the trip is over." b={<b />} /></li>
          </ul>
          <p className="muted small">{t("Part of Plus for the organiser; everyone on the trip can then add costs. Your own budget stays private.")}</p>
      </> },
  ];
  return (
    <section id="together">
      <h2>{t("Better with the people you travel with")}</h2>
      <p>{t("Follow your friends' plans as far as they let you, and Vagemo does the noticing: who will be in the same city as you, and when.")}</p>
      <Tour label={t("Screenshots of travelling with friends")} slides={slides} />
    </section>
  );
}

function Been() {
  const slides: Slide[] = [
    { name: "been", tab: t("Your map"), title: t("Your own map of the world"), size: [2400, 1240], phone: [780, 1400], alt: t("A world map with the countries someone has visited filled in, beside a count of countries, share of the world and continents"),
      body: <p>{t("Countries you've visited are filled in, with a count of how much of the world and how many continents that makes. Mark where you've lived, and add the cities you know.")}</p> },
    { name: "compare", tab: t("Compare"), title: t("Compare with friends"), size: [1640, 1520], phone: [780, 1400], alt: t("Two people's travel history on one map: countries both have visited, and those only one of them has"),
      body: <>
          <p>{t("Share your list with the people you let follow you, and see how alike your maps are: the countries you've both seen, the ones only one of you knows, and how much of the world you cover together. Two people who've been to opposite halves of the map have the most to tell each other.")}</p>
          <p className="muted small">{t("Private until you share it. Notes and years stay yours.")}</p>
      </> },
    { name: "leaderboard", tab: t("Leaderboard"), title: t("How much of the world have you covered?"), size: [1640, 1520], phone: [780, 1400], alt: t("A leaderboard: share of the world covered, countries, continents, capital cities and countries lived in, each with a position among friends and among all travellers, and a table ranking three friends"),
      body: <>
          <p>{t("Big countries count for more. Your map becomes a share of the world's land, next to how many countries, continents and capital cities you've been to and where you've lived. See where that puts you among your friends, and among everyone on Vagemo.")}</p>
          <p>{t("In the top 5, the top 10 or the top quarter? Post it as a story, with your map on it.")}</p>
          <p className="muted small">{t("Only friends who share their history are named. Everyone else is counted, never shown.")}</p>
      </> },
    { name: "friends", tab: t("Friends' tips"), title: t("Ask the friend who's been"), size: [1800, 1668], phone: [780, 1400], alt: t("A world map of the countries friends have been to, with one country picked: who has been there, a button to ask for tips, and the tips they left"),
      body: <>
          <p>{t("See every friend's countries on one map. Tap one to find out who has been there, and ask them what they'd recommend: where to stay, where to eat, what to skip. Their tips are kept with the place, and count when Vagemo suggests where to go next.")}</p>
          <p className="muted small">{t("Only for lists people chose to share, with the people they let follow them.")}</p>
      </> },
    { name: "starred", tab: t("Starred places"), title: t("Your recommendations, ready to send"), size: [1640, 1520], phone: [780, 1400], alt: t("A shared list of places in Portugal: a map with a pin for each, and each place with what kind it is, a note on why to go and a link to open it in maps"),
      body: <>
          <p>{t("Star the places you'd send a friend to, and the ones people have told you about. Each keeps its spot on the map, a link and your note on why it's worth it. Group them into lists: one for a city, one for a country.")}</p>
          <p>{t("When someone asks what to do in Lisbon, send the link. They read the list and its map without an account.")}</p>
          <p className="muted small">{t("Private until you make a link, which you can switch off again. Your own notes, and who told you about a place, are never on the page.")}</p>
      </> },
    { name: "together", tab: t("Together"), title: t("The places you went together"), size: [1640, 1520], phone: [780, 1400], alt: t("A world map with pins on the places someone has travelled to with friends, and each friend's name to filter by"),
      body: <>
          <p>{t("Group trips and stays where you said who came along add up to a map of their own: everywhere you've been with other people, and who with. Pick a name to see only the places you shared.")}</p>
      </> },
    { name: "now", tab: t("Right now"), title: t("Who's where right now"), size: [1640, 1520], phone: [780, 1400], alt: t("A world map with a pin for each friend who shows the city they are in, and the list below it"),
      body: <>
          <p>{t("If your friends want you to know, see the city each of them is in today. Show yours from your plans, or set a city for a few days.")}</p>
          <p className="muted small">{t("Off until you switch it on. Only ever a city, never an address, and it stops by itself.")}</p>
      </> },
    { name: "notes", tab: t("Travel days"), title: t("Tell family you've set off, and that you've arrived"), size: [1640, 1520], phone: [780, 1400], alt: t("The travel days settings: three family members, two of whom get the notes, a button to tell them you've arrived, and the notes sent lately"),
      body: <>
          <p>{t("Choose the people who worry. They get a short email when a flight, train or bus you've booked is due to leave, and another when you say you've arrived.")}</p>
          <p>{t("The day before each trip, you get an email of your own: what's booked, what's still to do and notes on the place.")}</p>
          <p className="muted small">{t("They don't need an account. Each person is asked once, hears nothing more until they say yes, and can stop it themselves.")}</p>
      </> },
  ];
  return (
    <section className="tint" id="been">
      <h2>{t("Everywhere you've been, on one map")}</h2>
      <p>{t("Keep your travel history next to your plans. Tick countries on the map, paste a list you already keep, or add cities. Trips you plan here are added by themselves once you've taken them.")}</p>
      <Tour label={t("Screenshots of your travel history")} slides={slides} />
    </section>
  );
}

function Sharing() {
  return (
    <section>
      <h2>{t("You choose who sees what")}</h2>
      <p>{t("New stays are private until you share them. People ask to follow you, and you pick how much each one sees. Here is one stay at each level:")}</p>
      <dl className="levels">
        <div><dt>{t("Busy")}</dt><dd className="busy">{t("Away, 8 Jan to 12 Feb")}</dd></div>
        <div><dt>{t("Location")}</dt><dd>{t("Lisbon, 8 Jan to 12 Feb")}</dd></div>
        <div><dt>{t("Details")}</dt><dd>{t("Lisbon flat, 8 Jan to 12 Feb, with the surf weekend on 23 Jan")}</dd></div>
        <div><dt>{t("Full")}</dt><dd>{t("All of that, plus your notes and bookings")}</dd></div>
      </dl>
      <p>{t("Options you're still weighing up stay private unless you ask someone to compare them with you, and they don't set off overlap emails. On a group trip the others see the trip, not the rest of your plans. Your travel history is yours alone until you choose to share it.")}</p>
      <h3 style={{ marginTop: "2.5rem" }}>{t("What the AI sees")}</h3>
      <p>{t("When Vagemo researches your trips, it sends the AI your places and dates, nationalities, passport expiry month, interests and to-do titles. It leaves out your name, notes, bookings, spending and other people's plans. If you connect your own assistant, you choose whether it can see bookings and money.")}</p>
      <p>{t("We don't sell your data or train AI on it. You can download or delete everything whenever you like.")}</p>
    </section>
  );
}

const PRICES = { plus: { monthly: 6, yearly: 48 }, max: { monthly: 15, yearly: 120 } };
// The Team plan, per person: not on sale yet, so an expected price only.
const TEAM = { monthly: 8, yearly: 72, from: 5, upTo: 50 };

function Price({ plan, yearly }: { plan: keyof typeof PRICES; yearly: boolean }) {
  const p = PRICES[plan];
  const saving = Math.round((1 - p.yearly / (p.monthly * 12)) * 100);
  return (
    <>
      <p className="price">{t("€{amount}", { amount: yearly ? p.yearly / 12 : p.monthly })}<small>{t("a month")}</small></p>
      <p className="muted">{yearly ? <><T text="€{yearly} paid once a year · <span>{saving}% less</span>" yearly={p.yearly} span={<span className="saving" />} saving={saving} /></> : <><T text="or €{yearly} a year" yearly={p.yearly} /></>}</p>
    </>
  );
}

function Pricing() {
  const [yearly, setYearly] = useState(true);
  return (
    <section id="pricing">
      <h2>{t("Free during early access")}</h2>
      <p>{t("During early access, everything is free. These are the plans we expect to offer afterwards, and prices may change.")}</p>
      <div className="billing" role="group" aria-label={t("Billing period")}>
        <button type="button" aria-pressed={!yearly} onClick={() => setYearly(false)}>{t("Monthly")}</button>
        <button type="button" aria-pressed={yearly} onClick={() => setYearly(true)}>{t("Yearly")}</button>
      </div>
      <div className="plans">
        <div>
          <h3>{t("Free")}</h3>
          <p className="price">{t("€{amount}", { amount: 0 })}</p>
          <p className="muted">{t("for good")}</p>
          <ul>
            <li>{t("Timeline, map, travel lines and calendar feed")}</li>
            <li>{t("Weigh up undecided plans side by side")}</li>
            <li>{t("Follow up to 5 people, with overlap alerts")}</li>
            <li>{t("Join group trips you're invited to")}</li>
            <li>{t("Your travel history, compared with friends")}</li>
            <li>{t("To-do list with Schengen and passport checks")}</li>
            <li>{t("Planning by chat with your own AI assistant")}</li>
          </ul>
        </div>
        <div className="featured">
          <h3>{t("Plus")}</h3>
          <Price plan="plus" yearly={yearly} />
          <ul>
            <li>{t("Everything in Free")}</li>
            <li>{t("AI research for your trips and undecided plans, with sources")}</li>
            <li>{t("An assistant that knows your plans, in the app and in your group trips")}</li>
            <li>{t("A guide to each place you're going to, written for the season")}</li>
            <li>{t("Start group trips: shared route, tasks and feed")}</li>
            <li>{t("Split costs on group trips, with receipts and export")}</li>
            <li>{t("Trips with bookings, budgets and shared costs")}</li>
            <li>{t("Follow as many people as you like")}</li>
          </ul>
        </div>
        <div>
          <h3>{t("Max")}</h3>
          <Price plan="max" yearly={yearly} />
          <ul>
            <li>{t("Everything in Plus")}</li>
            <li>{t("Research checked daily, with more of it each month")}</li>
            <li>{t("More of the assistant each month, and longer conversations")}</li>
            <li className="soon"><T text="Picks for you in each guide, from your travel style <em>being built</em>" em={<em />} /></li>
            <li className="soon"><T text="Flight price watching and live alerts <em>being built</em>" em={<em />} /></li>
          </ul>
        </div>
        <div className="team-plan">
          <h3>{t("Team")} <em className="soon-tag">{t("Coming soon")}</em></h3>
          <p className="price">{t("€{amount}", { amount: yearly ? TEAM.yearly / 12 : TEAM.monthly })}<small>{t("per person a month")}</small></p>
          <p className="muted">{yearly ? t("Expected price · €{yearly} per person, paid once a year", { yearly: TEAM.yearly }) : t("Expected price · or €{yearly} per person a year", { yearly: TEAM.yearly })}</p>
          <p className="muted">{t("From {from} people. More than {upTo}? Talk to us.", { from: TEAM.from, upTo: TEAM.upTo })}</p>
          <ul>
            <li>{t("Everything in Plus, for each member")}</li>
            <li className="soon">{t("A shared team space")}</li>
            <li className="soon">{t("A “Who's where” page: city and dates only")}</li>
            <li className="soon">{t("Each person chooses what the team sees")}</li>
          </ul>
          <p><a className="button" href="#teams">{t("Tell us about your team")}</a></p>
        </div>
      </div>
    </section>
  );
}

function Teams() {
  // A refused form comes back empty from the server: put back what was typed.
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const el = form.current;
    if (!el || location.hash !== "#team-try-again") return;
    try {
      const kept = JSON.parse(sessionStorage.getItem("team-form") ?? "{}") as Record<string, string>;
      for (const [name, value] of Object.entries(kept)) {
        const field = el.elements.namedItem(name);
        if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement || field instanceof HTMLTextAreaElement) field.value = value;
      }
    } catch { /* nothing kept */ }
  }, []);
  const keep = () => {
    const el = form.current;
    if (!el) return;
    const kept: Record<string, string> = {};
    for (const name of ["company", "email", "size", "kind", "uses_now"]) {
      const field = el.elements.namedItem(name);
      if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement || field instanceof HTMLTextAreaElement) kept[name] = field.value;
    }
    try { sessionStorage.setItem("team-form", JSON.stringify(kept)); } catch { /* private window */ }
  };
  return (
    <section id="teams">
      <div className="cols provider">
        <div>
          <p className="kicker">{t("For teams · coming")}</p>
          <h2>{t("Know who's where, without watching anyone")}</h2>
          <p>{t("For remote teams and people who organise trips for others. We plan a shared space for the team's trips and a “Who's where” page that shows a city and dates, nothing more. Each person chooses what the team sees, and can leave at any time.")}</p>
          <p className="muted small">{t("This isn't open yet, and nothing is sold here. Leave your details and we'll write when the first teams are invited. The price shown is what we expect; it may change.")}</p>
        </div>
        <div>
          <h3>{t("Tell us about your team")}</h3>
          <p className="note" id="team-thanks" role="status">{t("Thank you. We'll write when the Team plan opens.")}</p>
          <p className="note bad" id="team-try-again" role="alert">{t("That didn't work. Check the company name and email, and try again in a while.")}</p>
          <form ref={form} onSubmit={keep} method="post" action={`${APP}/teams/interest/`} className="provider-form">
            <input type="hidden" name="language" value={info().short} />
            <Tag />
            <label htmlFor="t-company">{t("Company name")}</label>
            <input id="t-company" name="company" required maxLength={120} autoComplete="organization" />
            <label htmlFor="t-email">{t("Work email")}</label>
            <input id="t-email" name="email" type="email" required maxLength={254} autoComplete="email" />
            <label htmlFor="t-size">{t("How many people")}</label>
            <select id="t-size" name="size" defaultValue="2-10">
              <option value="2-10">{t("5 to 10")}</option>
              <option value="11-25">{t("11 to 25")}</option>
              <option value="26-50">{t("26 to 50")}</option>
              <option value="51+">{t("More than 50")}</option>
            </select>
            <label htmlFor="t-kind">{t("What you are")}</label>
            <select id="t-kind" name="kind" defaultValue="remote">
              <option value="remote">{t("A remote team")}</option>
              <option value="agency">{t("A travel agency or trip organiser")}</option>
              <option value="other">{t("Something else")}</option>
            </select>
            <label htmlFor="t-uses"><T text="What you use now <span>(optional)</span>" span={<span className="muted" />} /></label>
            <input id="t-uses" name="uses_now" maxLength={200} placeholder={t("e.g. a shared spreadsheet")} />
            <div className="trap" aria-hidden="true"><label>{t("Leave this empty")}{" "}<input name="website3" tabIndex={-1} autoComplete="off" /></label></div>
            <button className="button">{t("Register interest")}</button>
          </form>
          <p className="small" style={{ marginTop: ".9rem" }}><T text="Used only to contact you about this. See the <a>privacy policy</a>." a={<a href={`${APP}/privacy/${query()}`} />} /></p>
        </div>
      </div>
    </section>
  );
}

function Roadmap() {
  const cols: [string, string, string[]][] = [
    ["done", t("Working today"), [t("Planning and trip research through your own AI assistant"), t("Booking emails turned into drafts"), t("Schengen and passport checks"), t("Timeline, map, travel lines, overlaps and sharing"), t("Undecided plans with options and history"), t("Suggestions for where to go, by season"), t("Group trips, with shared costs"), t("Travel history, compared with friends"), t("Friends' tips on places, and who's where now"), t("A bucket list for someday, shared with friends"), t("Trips, bookings and budgets")]],
    ["next", t("Next"), [t("Research that runs by itself, every week and when your plans change"), t("Sign-up for everyone"), t("Picks for you in each place guide"), t("An iPhone app, then Android"), t("Tailor-made trips with local guides and small operators"), t("Offers from stays, guides and agencies, only for travellers who ask"), t("A daily price watch for flights and stays, with an alert when to book")]],
    ["idea", t("Ideas"), [t("Suggestions for where to stay"), t("A gear exchange between travellers: sell, swap, lend or give away kit"), t("Live travel and disaster alerts"), t("A concierge that can phone ahead for you")]],
  ];
  return (
    <section className="tint" id="roadmap">
      <h2>{t("What works, and what comes next")}</h2>
      <p>{t("Drawn the way Vagemo draws plans: solid is confirmed, hatched is tentative, dashed is an idea.")}</p>
      <div className="road">
        {cols.map(([kind, title, items]) => (
          <div key={kind}><h3 className={kind}>{title}</h3><ul>{items.map((i) => <li key={i}>{i}</li>)}</ul></div>
        ))}
      </div>
    </section>
  );
}

function Tailor() {
  const steps: [string, string][] = [
    [t("Say what you want"), t("Where, when, who's coming, what matters and what to avoid.")],
    [t("Vagemo drafts the trip"), t("Day by day, around local guides, family-run stays and small operators, in the right season.")],
    [t("We ask them for you"), t("You approve each message; Vagemo writes to them and brings back dates and prices.")],
    [t("You choose and book"), t("It all lands in your trip, with the bookings and the to-do list.")],
  ];
  return (
    <section className="tint" id="tailor">
      <p className="kicker">{t("Tailor-made trips · coming")}</p>
      <h2>{t("A whole trip, built from the people who live there")}</h2>
      <p>{t("The easy way to book a big trip is a package from a big tour company. The better trip is usually a local guide, a family guesthouse and a small operator who knows the valley, but finding and writing to each of them takes weeks. Vagemo will do that part.")}</p>
      <ol className="steps">
        {steps.map(([title, text], i) => <li key={title}><span>{i + 1}</span><h3>{title}</h3><p>{text}</p></li>)}
      </ol>
      <p className="muted small"><T text="On the roadmap, starting small with a few places and partners we know. A small planning fee, shown before you confirm; more of what you pay stays where you travel. Are you a guide or a small operator? <a>Register as a provider</a>." a={<a href="#providers" />} /></p>
    </section>
  );
}

function Watch() {
  const steps: [string, string][] = [
    [t("Set the budget"), t("For flights, for where you sleep and for each day there. For one trip, or for each option you're still deciding between.")],
    [t("It checks every day"), t("Flights and places to stay for your dates, and for nearby dates if yours can move. Stays, guides and agencies can send an offer too, if you ask for them.")],
    [t("An alert when it's a good one"), t("When a price is low for that route and season and fits your budget, you hear straight away, with what it found and why now.")],
    [t("You book"), t("The link goes to the airline or the booking site. Vagemo never books or pays for you.")],
  ];
  return (
    <section id="watch">
      <p className="kicker">{t("Price watch · coming")}</p>
      <h2>{t("Told when it's the right moment to book")}</h2>
      <p>{t("A tentative trip to Marrakesh, or only an idea: somewhere warm in March, a few places you're weighing. Give Vagemo a budget for flights, a place to stay and daily costs, and it will check prices every day, so you don't have to.")}</p>
      <ol className="steps">
        {steps.map(([title, text], i) => <li key={title}><span>{i + 1}</span><h3>{title}</h3><p>{text}</p></li>)}
      </ol>
      <p className="muted small">{t("On the roadmap. Prices come from the sites we check and can change before you book. When you book through a link in an alert, that site may pay Vagemo a commission; it doesn't change what you're shown or what you pay.")}</p>
    </section>
  );
}

function Providers() {
  return (
    <section id="providers">
      <div className="cols provider">
        <div>
          <p className="kicker">{t("For travel businesses · coming")}</p>
          <h2>{t("Meet travellers while they're still deciding")}</h2>
          <p>{t("Most travel marketing reaches people after they've booked. Vagemo knows, with their permission, when someone is weighing two weeks in the Dolomites against Slovenia in September. We're building a way for stays, guides, tour operators and agencies to answer that with an offer.")}</p>
          <ul className="ticks">
            <li><T text="<b>The traveller asks first.</b> People choose, trip by trip, to hear from businesses. Nobody else is ever shown to you." b={<b />} /></li>
            <li><T text="<b>You see the request, not the person</b>: a place, rough dates, the size of the group and what they care about. No names, no emails, until they reply." b={<b />} /></li>
            <li><T text="<b>You answer with something real</b>: a room for those dates, a guided day, a whole itinerary. It appears beside their options, marked as an offer." b={<b />} /></li>
            <li><T text="<b>A business subscription</b>, not a fee per click. Pricing is being worked out with the first partners: get in touch." b={<b />} /></li>
          </ul>
          <p className="muted small">{t("This isn't open yet. Leave your details and we'll write when the first partners are invited. Travellers' plans are never sold or handed over; that doesn't change.")}</p>
        </div>
        <div>
          <h3>{t("Register as a provider")}</h3>
          <p className="note" id="provider-thanks" role="status">{t("Thank you. We'll be in touch before providers can join.")}</p>
          <p className="note bad" id="provider-try-again" role="alert">{t("That didn't work. Check the business name and email, and try again in a while.")}</p>
          <form method="post" action={`${APP}/providers/interest/`} className="provider-form">
            <input type="hidden" name="language" value={info().short} />
            <label htmlFor="p-business">{t("Business name")}</label>
            <input id="p-business" name="business" required maxLength={120} autoComplete="organization" />
            <label htmlFor="p-kind">{t("What you offer")}</label>
            <select id="p-kind" name="kind" defaultValue="stay">
              <option value="stay">{t("Somewhere to stay")}</option>
              <option value="tours">{t("Tours, guides or activities")}</option>
              <option value="agency">{t("Travel agency or trip planner")}</option>
              <option value="transport">{t("Transport or transfers")}</option>
              <option value="work">{t("Co-working or studio")}</option>
              <option value="other">{t("Something else")}</option>
            </select>
            <label htmlFor="p-where">{t("Where")}</label>
            <input id="p-where" name="where" maxLength={160} placeholder={t("e.g. Lisbon and the Alentejo")} />
            <label htmlFor="p-email">{t("Work email")}</label>
            <input id="p-email" name="email" type="email" required maxLength={254} autoComplete="email" />
            <label htmlFor="p-site"><T text="Website <span>(optional)</span>" span={<span className="muted" />} /></label>
            <input id="p-site" name="site" type="url" maxLength={200} placeholder={t("https://")} />
            <div className="trap" aria-hidden="true"><label>{t("Leave this empty")}{" "}<input name="website2" tabIndex={-1} autoComplete="off" /></label></div>
            <button className="button">{t("Register interest")}</button>
          </form>
          <p className="small" style={{ marginTop: ".9rem" }}><T text="Used only to contact you about this. See the <a>privacy policy</a>." a={<a href={`${APP}/privacy/${query()}`} />} /></p>
        </div>
      </div>
    </section>
  );
}

function Join() {
  return (
    <section className="join" id="join">
      <div className="cols">
        <div>
          <h2>{t("Join the waiting list")}</h2>
          <p>{t("Leave your email and we'll write when sign-up opens. Until then you get a short weekly note: three places that are at their best in the weeks ahead, and why.")}</p>
          {/* After the form is sent, and after the link in the email: the form makes way (site.css, .done). */}
          <div className="done" id="joined" role="status">
            <p><span className="tag">{t("One more step")}</span></p>
            <h2>{t("Check your inbox")}</h2>
            <p>{t("We've sent you an email with a link. Open it to confirm your address, and you're on the list.")}</p>
            <p className="small muted">{t("It can take a minute or two. If it doesn't come, look in your spam folder.")}</p>
          </div>
          <div className="done" id="confirmed" role="status">
            <p><span className="tag ok">{t("Confirmed")}</span></p>
            <h2>{t("You're on the list")}</h2>
            <p>{t("Thank you. We'll write as soon as sign-up opens. Until then, look out for a short note each week: three places at their best in the weeks ahead, and why.")}</p>
            <p><a className="arrow" href="#top">{t("See what Vagemo does")}</a></p>
          </div>
          <p className="note bad" id="link-expired" role="alert">{t("That link has expired. Leave your address again and we'll send a new one.")}</p>
          <p className="note bad" id="try-again" role="alert">{t("That didn't work. Check the address and try again in a while.")}</p>
          <form method="post" action={`${APP}/newsletter/`}>
            <input type="hidden" name="language" value={info().short} />
            <Tag />
            <label htmlFor="email">{t("Email address")}</label>
            <div className="row"><input id="email" name="email" type="email" required maxLength={254} autoComplete="email" /><button className="button">{t("Join the list")}</button></div>
            <div className="trap" aria-hidden="true"><label>{t("Leave this empty")}{" "}<input name="website" tabIndex={-1} autoComplete="off" /></label></div>
          </form>
          <p className="small" style={{ marginTop: ".9rem" }}><T text="We use your address only for this. See the <a>privacy policy</a>." a={<a href={`${APP}/privacy/${query()}`} />} /></p>
        </div>
        <div id="invited">
          <h2>{t("Have an invite?")}</h2>
          <p>{t("Vagemo is invite-only for now. If someone who uses it has invited you, open the link in their email to create your account.")}</p>
          <p><T text="Already have an account? <a>Sign in</a>." a={<a href={`${APP}/${query()}`} />} /></p>
          <p><T text="Run a travel business? <a>Register as a provider</a>." a={<a href="#providers" />} /></p>
        </div>
      </div>
    </section>
  );
}

export default function Home() {
  useReveal();
  return (
    <>
      <Header />
      <Hero />
      <main>
        <Play />
        <Legwork />
        <Assistant />
        <Features />
        <Explore />
        <Where />
        <Someday />
        <On />
        <Together />
        <Been />
        <Sharing />
        <Pricing />
        <Teams />
        <Roadmap />
        <Watch />
        <Tailor />
        <Providers />
        <Join />
      </main>
      <footer>
        <span>{t("Vagemo, from the Esperanto for wanderlust")}</span>
        <a href={`${APP}/terms/${query()}`}>{t("Terms")}</a>
        <a href={`${APP}/privacy/${query()}`}>{t("Privacy")}</a>
        <a href={`${APP}/contact/${query()}`}>{t("Contact")}</a>
        <Languages />
      </footer>
    </>
  );
}
