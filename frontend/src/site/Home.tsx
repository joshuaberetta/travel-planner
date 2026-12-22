import { useEffect, useRef, useState } from "react";
import LinesDemo from "./LinesDemo";

const APP = "https://app.vagemo.com";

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
      <nav className="bar" aria-label="Main">
        <a className="brand" href="/">✈︎ Vagemo</a>
        <div className="menu" id="menu" popover="auto" ref={menu} onClick={close}>
          <a href="#legwork">What it does</a>
          <a href="#assistant">With your AI</a>
          <a href="#features">Your plans</a>
          <a href="#explore">Deciding</a>
          <a href="#together">With friends</a>
          <a href="#pricing">Pricing</a>
          <a className="button join-link" href="#join">Join the waiting list</a>
        </div>
        <a className="button signin" href={`${APP}/`}>Sign in</a>
        <button className="burger" type="button" popoverTarget="menu" aria-label="Menu"><i /></button>
      </nav>
    </header>
  );
}

function Shot({ name, alt, size, phone, lazy = true }: { name: string; alt: string; size: [number, number]; phone: [number, number]; lazy?: boolean }) {
  return (
    <picture>
      <source media="(max-width: 760px)" srcSet={`img/${name}-phone.webp`} width={phone[0]} height={phone[1]} />
      <img src={`img/${name}.webp`} width={size[0]} height={size[1]} loading={lazy ? "lazy" : undefined} alt={alt} />
    </picture>
  );
}

function Hero() {
  const trips = [
    ["personal", "Lisbon", "8 Jan to 12 Feb", "ok", "Ready to confirm", "Your flight, ready to add", "Taken from the booking email, with times and reference."],
    ["joint", "Marrakesh", "4 to 18 Mar", "", "Do by 3 Jan", "Renew your passport", "It runs out less than six months after this trip."],
    ["work", "London", "3 to 9 May", "", "Do before you fly", "Apply for a UK ETA", "Your passport needs this permit. Source: GOV.UK"],
    ["work", "Athens", "30 May to 5 Jun", "", "Still open", "Nowhere to stay yet", "And Tomas is in town from 1 June."],
  ];
  return (
    <div className="hero-band">
      <div className="hero">
        <h1>The travel planner that does the legwork</h1>
        <p>Vagemo is your AI travel concierge. Say where you're going, and it looks up the entry rules, checks your documents, sorts your bookings and tells you what to do, and by when. Your whole travelling life sits in one place: where you've been, where you're going, and what you haven't decided yet.</p>
        <div className="go"><a className="button" href="#join">Join the waiting list</a> <a className="arrow" href="#invited">I have an invite</a></div>
      </div>
      <div className="desk">
        <p className="ask"><b>You add</b> four trips</p>
        <p className="ask got"><b>Vagemo comes back with</b> what each one needs</p>
        <ul className="trips" tabIndex={0} aria-label="Example trips and what each one needs">
          {trips.map(([kind, place, dates, tag, due, title, text]) => (
            <li key={place}>
              <div className={`stay ${kind}`}><b>{place}</b> {dates}</div>
              <div className="found"><span className={`tag ${tag}`.trim()}>{due}</span><h2>{title}</h2><p>{text}</p></div>
            </li>
          ))}
        </ul>
        <p className="muted small eg">An example, with made-up people and plans.</p>
      </div>
      <aside className="word" aria-label="About the name">
        <p>
          <dfn lang="eo">vagemo</dfn>
          <span className="say">vah-GEH-mo <span lang="eo-fonipa">/vaˈɡemo/</span></span>
          <span className="kind">noun, Esperanto</span>
        </p>
        <p>The urge to wander: wanderlust. From <i lang="eo">vagi</i>, to roam, and <i lang="eo">-em-</i>, an inclination towards.</p>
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
      <h2>Press play, and watch your year go by</h2>
      <p>Every trip you and your friends have planned, on one map. Each person moves from place to place as the dates run forward, and you can see where your paths cross. Behind every stop, Vagemo is already working out what it takes to get there.</p>
      <div className="shot play-shot">
        <video ref={video} muted loop playsInline preload="metadata" poster="img/play.webp" width={1440} height={840}
          onPlay={() => setPaused(false)} onPause={() => setPaused(true)}
          aria-label="A world map playing through a year: three people move between their stays along flight paths as the date advances">
          <source src="img/play.mp4" type="video/mp4" />
        </video>
        <button type="button" className="play-toggle" onClick={toggle} aria-pressed={!paused}>
          {paused ? (still ? "Play the year" : "Play") : "Pause"}
        </button>
      </div>
      <p className="muted small" style={{ marginTop: ".75rem" }}>Recorded from the app, with made-up people and plans.</p>
    </section>
  );
}

function Legwork() {
  const asks = [
    ["Do I need a visa?", "It looks up entry rules for your passports, how long you can stay and when to apply, and links the official source."],
    ["Are my documents in order?", "It checks your passport's expiry date and your Schengen days against every stay you've planned."],
    ["Where did that booking go?", "Your AI assistant can turn a confirmation email into a draft booking, matched to the right trip. You check it and confirm."],
    ["What have I forgotten?", "It points out trips with nowhere to stay, plans that clash and work expenses you haven't claimed."],
    ["What should I know when I land?", "It gathers notes on money, SIM cards, plugs, getting around and which neighbourhoods suit a longer stay."],
    ["Who do I know there?", "It reminds you to write to friends who live nearby, and tells you when someone you follow will be in town."],
  ];
  return (
    <section id="legwork">
      <h2>The fiddly part of travel, taken care of</h2>
      <p>Choosing where to go is the fun bit. Vagemo works on the rest: the small questions that take an evening of searching, and the ones you only think of at the airport.</p>
      <dl className="asks">
        {asks.map(([q, a]) => <div key={q}><dt>{q}</dt><dd>{a}</dd></div>)}
      </dl>
      <div className="pair flip">
        <div>
          <h3>It tells you before it's a problem</h3>
          <p>Everything lands on one to-do list, most urgent first, with a date to act by. Urgent items are emailed straight away and the rest come in a weekly round-up. Always confirm entry rules with the official source.</p>
        </div>
        <div><Shot name="todo" size={[1376, 484]} phone={[716, 870]} alt="A to-do item warning that a passport may expire too soon for a stay in Marrakesh" /></div>
      </div>
    </section>
  );
}

function Assistant() {
  return (
    <section className="night" id="assistant">
      <div className="cols">
        <div>
          <h2>Plan a trip by talking about it</h2>
          <p>Connect the AI assistant or agent you already use, and it works directly in your Vagemo plans. Ask a question, paste in an itinerary or tell it what changed.</p>
          <p>Vagemo has its own connector, built on MCP, the open standard for giving assistants tools. It works with any assistant or agent that supports MCP, whichever company or model is behind it, and nearly everything in the app can be done through it.</p>
          <h3>You stay in charge</h3>
          <ul>
            <li>Bookings it reads from your emails wait as drafts until you confirm them.</li>
            <li>Changes it makes to your stays are logged, and you can undo them.</li>
            <li>Vagemo never books, pays or applies for anything. That step is always yours.</li>
          </ul>
        </div>
        <div className="chat" role="group" aria-label="Example conversation with an AI assistant">
          <p className="me">I'm going to Marrakesh with Tomas, 4 to 18 March. What do I need to sort out?</p>
          <div className="ai">
            <p>I've added it to your timeline, with Tomas. You don't need a visa for a stay this short on your Dutch passport. Two things to sort out:</p>
            <ol>
              <li><b>Your passport.</b> It expires on 1 September, which may be too soon. Start renewing by 3 January.</li>
              <li><b>Somewhere to stay.</b> Nothing is booked yet.</li>
            </ol>
          </div>
          <p className="me">Put the passport on my list. Here's the flight confirmation.</p>
          <div className="ai"><p>Done. The flight is in your drafts, ready for you to confirm.</p></div>
        </div>
      </div>
    </section>
  );
}

function Features() {
  return (
    <section id="features">
      <h2>Your year, the way you'd draw it</h2>
      <p>This is what the AI works from, and it's a good planner in its own right. Plans don't have to be finished to go in: dates can be exact, approximate or just a month, and a stay can be confirmed, tentative or only an idea. See them as a timeline, on a map, or as travel lines.</p>
      <div className="shot lead-shot" tabIndex={0} role="group" aria-label="Screenshot of the timeline">
        <Shot name="timeline" size={[2400, 1136]} phone={[780, 1400]} alt="The timeline in Vagemo: three people's stays as cards from January to April, with flights between them and the days they are in the same place marked in pink" />
      </div>
      <p className="muted small" style={{ marginTop: ".75rem" }}>Screenshots show made-up people and plans.</p>

      <div className="pair">
        <div>
          <h3>The whole year on a map</h3>
          <p>See where everyone is headed. Flight paths join each person's stays in date order, and dotted ones lead to plans that aren't firm yet. On a phone the map fills the screen, with your stays in a strip to swipe through.</p>
        </div>
        <div className="shot"><Shot name="map" size={[2400, 1600]} phone={[780, 1400]} alt="A world map with pins and flight paths for three people's stays, and the list of stays beside it" /></div>
      </div>

      <div className="pair flip">
        <div>
          <h3>Bookings and budgets with the trip</h3>
          <p>Group stays into a trip and keep its flights, trains, lodging and spending together, in any currency. Share a cost and see who owes whom.</p>
        </div>
        <div className="shot"><Shot name="trip" size={[1440, 1144]} phone={[780, 1516]} alt="A trip's flight, flat and train bookings, with its budget and spending" /></div>
      </div>

      <p className="feed">Vagemo also feeds your calendar: subscribe from Google Calendar, Apple Calendar or Outlook with a private link.</p>
    </section>
  );
}

function Where() {
  return (
    <section id="where">
      <h2>Free in August and no idea where to go?</h2>
      <p>Start with when. Vagemo keeps a season bank: for places around the world, what each month is really like. Give it a gap in your year and it suggests where to spend it.</p>
      <div className="pair">
        <div>
          <h3>The right place at the right time</h3>
          <ul className="ticks">
            <li><b>Weather, crowds and prices</b>, month by month, with the months to avoid said plainly.</li>
            <li><b>What's on</b>: the harvest, the festival, the whales offshore, the first week the passes open.</li>
            <li><b>Matched to you</b>: it reads what you like, and can keep to places that are quiet, easy on the budget or new to you.</li>
            <li><b>Straight into your plans</b>: pick a few and they become options to compare, side by side.</li>
          </ul>
          <p className="muted small">The bank starts from our own notes, and a research agent checks each place against tourist boards, weather records and travel guides, with links to what it read. The same bank feeds a weekly email: three places at their best in the weeks ahead.</p>
        </div>
        <div className="shot"><Shot name="ideas" size={[1640, 1520]} phone={[780, 1400]} alt="Where next: suggested places for March and April, each with why it suits those months, what is on, and a strip showing its whole year" /></div>
      </div>
    </section>
  );
}

function Explore() {
  return (
    <section className="tint" id="explore">
      <h2>Not decided yet? Try out each version of the year</h2>
      <p>June and July are open: Italy, Spain, or Colombia? Keep them as options instead of cluttering your plans. Each one branches off your line and joins it again at the next thing that's fixed, so you can see the whole year as if you had chosen it.</p>
      <LinesDemo />
      <div className="trio">
        <div><h3>Compared on what matters to you</h3><p>Say what counts, from must have to skip: getting around without a car, hiking nearby, easy remote work. Options are set side by side on each, in words, with no made-up scores.</p></div>
        <div><h3>Checked before you choose</h3><p>Each option is counted as if it were real: nights, distance, Schengen days, clashes, and which friends you'd meet. The best order of stops is worked out for you.</p></div>
        <div><h3>Nothing is lost</h3><p>Choose one and it becomes normal stays. The others are set aside and can be brought back, and every version of the plan is kept, so you can look back or restore one.</p></div>
      </div>
      <h3 style={{ marginTop: "3.5rem" }}>Travel lines</h3>
      <p>A new way to read a year: every person is a line, every place a station. Lines run together when you're in the same place, and split where a choice is still open.</p>
      <div className="shot lead-shot" tabIndex={0} role="group" aria-label="Screenshot of travel lines">
        <Shot name="lines" size={[2400, 1500]} phone={[780, 1400]} alt="Travel lines for three people: coloured lines through stations, meeting where stays overlap and branching for an undecided summer" />
      </div>
    </section>
  );
}

function Together() {
  return (
    <section id="together">
      <h2>Better with the people you travel with</h2>
      <p>Follow your friends' plans as far as they let you, and Vagemo does the noticing: who will be in the same city as you, and when.</p>
      <div className="pair">
        <div>
          <h3>Overlaps, found for you</h3>
          <p>When you and someone you follow will be in the same place, or near enough, Vagemo lists the dates and can email you. You choose how near counts, and whether to hear straight away or weekly.</p>
        </div>
        <div><Shot name="overlaps" size={[1376, 666]} phone={[716, 748]} alt="Two overlaps with Tomas: in January and February in Lisbon, and in June in Athens" /></div>
      </div>
      <div className="pair flip">
        <div>
          <h3>Plan a trip together</h3>
          <p>Turn a trip into a group trip and invite the others. Everyone sees the same route, and each person can join for all of it or only a part.</p>
          <ul className="ticks">
            <li><b>Tasks</b> with a name and a date, which show up on that person's own to-do list.</li>
            <li><b>Ideas and votes</b>, so the group can settle where to go next.</li>
            <li><b>Bookings</b> shared with the group, and who still has no flight or bed.</li>
            <li><b>Shared costs</b>, split fairly, with who owes whom.</li>
            <li><b>Budgets</b> that stay private unless you share yours.</li>
            <li><b>One feed</b> for messages and changes, instead of a chat nobody can find things in.</li>
          </ul>
          <p className="muted small">Starting a group trip is part of Plus. Joining one is free: invite friends by email or send them a link, and they can make an account from the invitation.</p>
        </div>
        <div className="shot"><Shot name="group" size={[1640, 1520]} phone={[780, 1400]} alt="A group trip to Morocco: three members, the route on a map with its stops in order, and tabs for tasks, ideas, bookings and the feed" /></div>
      </div>
      <div className="pair">
        <div>
          <h3>Split the costs, without the spreadsheet</h3>
          <p>Add what each person paid, in any currency, and how to share it: equally, by shares, by percentage or by exact amounts. Vagemo keeps the running balance and works out the fewest payments to settle up.</p>
          <ul className="ticks">
            <li><b>Receipts</b>: up to three photos on each cost.</li>
            <li><b>Settle up</b>: mark a payment as made and the balance follows.</li>
            <li><b>Export</b> to CSV or Excel when the trip is over.</li>
          </ul>
          <p className="muted small">Part of Plus for the organiser; everyone on the trip can then add costs. Your own budget stays private.</p>
        </div>
        <div className="shot"><Shot name="costs" size={[1640, 1520]} phone={[780, 1400]} alt="A group trip's shared costs: what was spent, who owes whom in euros and dirhams, the payments to settle up, and the list of costs with each person's part" /></div>
      </div>
    </section>
  );
}

function Been() {
  return (
    <section className="tint" id="been">
      <h2>Everywhere you've been, on one map</h2>
      <p>Keep your travel history next to your plans. Tick countries on the map, paste a list you already keep, or add cities. Trips you plan here are added by themselves once you've taken them.</p>
      <div className="shot lead-shot" tabIndex={0} role="group" aria-label="Screenshot of the travel history page">
        <Shot name="been" size={[2400, 1240]} phone={[780, 1400]} alt="A world map with the countries someone has visited filled in, beside a count of countries, share of the world and continents" />
      </div>
      <div className="pair">
        <div>
          <h3>Compare with friends</h3>
          <p>Share your list with the people you let follow you, and see how alike your maps are: the countries you've both seen, the ones only one of you knows, and how much of the world you cover together. Two people who've been to opposite halves of the map have the most to tell each other.</p>
          <p className="muted small">Private until you share it. Notes and years stay yours.</p>
        </div>
        <div className="shot"><Shot name="compare" size={[1640, 1520]} phone={[780, 1400]} alt="Two people's travel history on one map: countries both have visited, and those only one of them has" /></div>
      </div>
    </section>
  );
}

function Sharing() {
  return (
    <section>
      <h2>You choose who sees what</h2>
      <p>New stays are private until you share them. People ask to follow you, and you pick how much each one sees. Here is one stay at each level:</p>
      <dl className="levels">
        <div><dt>Busy</dt><dd className="busy">Away, 8 Jan to 12 Feb</dd></div>
        <div><dt>Location</dt><dd>Lisbon, 8 Jan to 12 Feb</dd></div>
        <div><dt>Details</dt><dd>Lisbon flat, 8 Jan to 12 Feb, with the surf weekend on 23 Jan</dd></div>
        <div><dt>Full</dt><dd>All of that, plus your notes and bookings</dd></div>
      </dl>
      <p>Options you're still weighing up are never shown to followers, and they don't set off overlap emails. On a group trip the others see the trip, not the rest of your plans. Your travel history is yours alone until you choose to share it.</p>
      <h3 style={{ marginTop: "2.5rem" }}>What the AI sees</h3>
      <p>When Vagemo researches your trips, it sends the AI your places and dates, nationalities, passport expiry month, interests and to-do titles. It leaves out your name, notes, bookings, spending and other people's plans. If you connect your own assistant, you choose whether it can see bookings and money.</p>
      <p>We don't sell your data or train AI on it. You can download or delete everything whenever you like.</p>
    </section>
  );
}

const PRICES = { plus: { monthly: 6, yearly: 48 }, max: { monthly: 15, yearly: 120 } };

function Price({ plan, yearly }: { plan: keyof typeof PRICES; yearly: boolean }) {
  const p = PRICES[plan];
  const saving = Math.round((1 - p.yearly / (p.monthly * 12)) * 100);
  return (
    <>
      <p className="price">€{yearly ? p.yearly / 12 : p.monthly}<small>a month</small></p>
      <p className="muted">{yearly ? <>€{p.yearly} paid once a year · <span className="saving">{saving}% less</span></> : <>or €{p.yearly} a year</>}</p>
    </>
  );
}

function Pricing() {
  const [yearly, setYearly] = useState(true);
  return (
    <section id="pricing">
      <h2>Free during early access</h2>
      <p>During early access, everything is free. These are the plans we expect to offer afterwards, and prices may change.</p>
      <div className="billing" role="group" aria-label="Billing period">
        <button type="button" aria-pressed={!yearly} onClick={() => setYearly(false)}>Monthly</button>
        <button type="button" aria-pressed={yearly} onClick={() => setYearly(true)}>Yearly</button>
      </div>
      <div className="plans">
        <div>
          <h3>Free</h3>
          <p className="price">€0</p>
          <p className="muted">for good</p>
          <ul>
            <li>Timeline, map, travel lines and calendar feed</li>
            <li>Weigh up undecided plans side by side</li>
            <li>Follow up to 5 people, with overlap alerts</li>
            <li>Join group trips you're invited to</li>
            <li>Your travel history, compared with friends</li>
            <li>To-do list with Schengen and passport checks</li>
          </ul>
        </div>
        <div className="featured">
          <h3>Plus</h3>
          <Price plan="plus" yearly={yearly} />
          <ul>
            <li>Everything in Free</li>
            <li>AI research for your trips, with sources</li>
            <li>Planning by chat with your own AI assistant</li>
            <li>Start group trips: shared route, tasks and feed</li>
            <li>Split costs on group trips, with receipts and export</li>
            <li>Trips with bookings, budgets and shared costs</li>
            <li>Follow as many people as you like</li>
          </ul>
        </div>
        <div>
          <h3>Max</h3>
          <Price plan="max" yearly={yearly} />
          <ul>
            <li>Everything in Plus</li>
            <li>Research checked daily, with more of it each month</li>
            <li className="soon">An assistant in the app and in group trips <em>being built</em></li>
            <li className="soon">A personal guide for each trip: culture, language, history and picks for you <em>being built</em></li>
            <li className="soon">Flight price watching and live alerts <em>being built</em></li>
          </ul>
        </div>
      </div>
    </section>
  );
}

function Roadmap() {
  const cols: [string, string, string[]][] = [
    ["done", "Working today", ["Planning and trip research through your own AI assistant", "Booking emails turned into drafts", "Schengen and passport checks", "Timeline, map, travel lines, overlaps and sharing", "Undecided plans with options and history", "Suggestions for where to go, by season", "Group trips, with shared costs", "Travel history, compared with friends", "Trips, bookings and budgets"]],
    ["next", "Next", ["Research that runs by itself, every week and when your plans change", "Sign-up for everyone", "An assistant in the app and in group trips", "An iPhone app, then Android", "Tailor-made trips with local guides and small operators", "Offers from stays, guides and agencies, only for travellers who ask"]],
    ["idea", "Ideas", ["Flight price watching", "Suggestions for where to stay", "Live travel and disaster alerts", "A concierge that can phone ahead for you"]],
  ];
  return (
    <section className="tint" id="roadmap">
      <h2>What works, and what comes next</h2>
      <p>Drawn the way Vagemo draws plans: solid is confirmed, hatched is tentative, dashed is an idea.</p>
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
    ["Say what you want", "Where, when, who's coming, what matters and what to avoid."],
    ["Vagemo drafts the trip", "Day by day, around local guides, family-run stays and small operators, in the right season."],
    ["We ask them for you", "You approve each message; Vagemo writes to them and brings back dates and prices."],
    ["You choose and book", "It all lands in your trip, with the bookings and the to-do list."],
  ];
  return (
    <section className="tint" id="tailor">
      <p className="kicker">Tailor-made trips · coming</p>
      <h2>A whole trip, built from the people who live there</h2>
      <p>The easy way to book a big trip is a package from a big tour company. The better trip is usually a local guide, a family guesthouse and a small operator who knows the valley, but finding and writing to each of them takes weeks. Vagemo will do that part.</p>
      <ol className="steps">
        {steps.map(([title, text], i) => <li key={title}><span>{i + 1}</span><h3>{title}</h3><p>{text}</p></li>)}
      </ol>
      <p className="muted small">On the roadmap, starting small with a few places and partners we know. A small planning fee, shown before you confirm; more of what you pay stays where you travel. Are you a guide or a small operator? <a href="#providers">Register as a provider</a>.</p>
    </section>
  );
}

function Providers() {
  return (
    <section id="providers">
      <div className="cols provider">
        <div>
          <p className="kicker">For travel businesses · coming</p>
          <h2>Meet travellers while they're still deciding</h2>
          <p>Most travel marketing reaches people after they've booked. Vagemo knows, with their permission, when someone is weighing two weeks in the Dolomites against Slovenia in September. We're building a way for stays, guides, tour operators and agencies to answer that with an offer.</p>
          <ul className="ticks">
            <li><b>The traveller asks first.</b> People choose, trip by trip, to hear from businesses. Nobody else is ever shown to you.</li>
            <li><b>You see the request, not the person</b>: a place, rough dates, the size of the group and what they care about. No names, no emails, until they reply.</li>
            <li><b>You answer with something real</b>: a room for those dates, a guided day, a whole itinerary. It appears beside their options, marked as an offer.</li>
            <li><b>A business subscription</b>, not a fee per click. Pricing is being worked out with the first partners: get in touch.</li>
          </ul>
          <p className="muted small">This isn't open yet. Leave your details and we'll write when the first partners are invited. Travellers' plans are never sold or handed over; that doesn't change.</p>
        </div>
        <div>
          <h3>Register as a provider</h3>
          <p className="note" id="provider-thanks" role="status">Thank you. We'll be in touch before providers can join.</p>
          <p className="note bad" id="provider-try-again" role="alert">That didn't work. Check the business name and email, and try again in a while.</p>
          <form method="post" action={`${APP}/providers/interest/`} className="provider-form">
            <label htmlFor="p-business">Business name</label>
            <input id="p-business" name="business" required maxLength={120} autoComplete="organization" />
            <label htmlFor="p-kind">What you offer</label>
            <select id="p-kind" name="kind" defaultValue="stay">
              <option value="stay">Somewhere to stay</option>
              <option value="tours">Tours, guides or activities</option>
              <option value="agency">Travel agency or trip planner</option>
              <option value="transport">Transport or transfers</option>
              <option value="work">Co-working or studio</option>
              <option value="other">Something else</option>
            </select>
            <label htmlFor="p-where">Where</label>
            <input id="p-where" name="where" maxLength={160} placeholder="e.g. Lisbon and the Alentejo" />
            <label htmlFor="p-email">Work email</label>
            <input id="p-email" name="email" type="email" required maxLength={254} autoComplete="email" />
            <label htmlFor="p-site">Website <span className="muted">(optional)</span></label>
            <input id="p-site" name="site" type="url" maxLength={200} placeholder="https://" />
            <div className="trap" aria-hidden="true"><label>Leave this empty <input name="website2" tabIndex={-1} autoComplete="off" /></label></div>
            <button className="button">Register interest</button>
          </form>
          <p className="small" style={{ marginTop: ".9rem" }}>Used only to contact you about this. See the <a href={`${APP}/privacy/`}>privacy policy</a>.</p>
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
          <h2>Join the waiting list</h2>
          <p>Leave your email and we'll write when sign-up opens. Until then you get a short weekly note: three places that are at their best in the weeks ahead, and why.</p>
          <p className="note" id="joined" role="status">You're on the list. Check your inbox for an email to confirm.</p>
          <p className="note" id="confirmed" role="status">Confirmed, thank you. We'll write when sign-up opens.</p>
          <p className="note bad" id="link-expired" role="alert">That link has expired. Leave your address again and we'll send a new one.</p>
          <p className="note bad" id="try-again" role="alert">That didn't work. Check the address and try again in a while.</p>
          <form method="post" action={`${APP}/newsletter/`}>
            <label htmlFor="email">Email address</label>
            <div className="row"><input id="email" name="email" type="email" required maxLength={254} autoComplete="email" /><button className="button">Join the list</button></div>
            <div className="trap" aria-hidden="true"><label>Leave this empty <input name="website" tabIndex={-1} autoComplete="off" /></label></div>
          </form>
          <p className="small" style={{ marginTop: ".9rem" }}>We use your address only for this. See the <a href={`${APP}/privacy/`}>privacy policy</a>.</p>
        </div>
        <div id="invited">
          <h2>Have an invite?</h2>
          <p>Vagemo is invite-only for now. If someone who uses it has invited you, open the link in their email to create your account.</p>
          <p>Already have an account? <a href={`${APP}/`}>Sign in</a>.</p>
          <p>Run a travel business? <a href="#providers">Register as a provider</a>.</p>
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
        <Where />
        <Explore />
        <Together />
        <Been />
        <Sharing />
        <Pricing />
        <Tailor />
        <Roadmap />
        <Providers />
        <Join />
      </main>
      <footer>
        <span>Vagemo, from the Esperanto for wanderlust</span>
        <a href={`${APP}/terms/`}>Terms</a>
        <a href={`${APP}/privacy/`}>Privacy</a>
        <a href={`${APP}/contact/`}>Contact</a>
      </footer>
    </>
  );
}
