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
          <a href="#claude">With Claude</a>
          <a href="#features">Your plans</a>
          <a href="#explore">Undecided?</a>
          <a href="#together">Together</a>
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
        <p>Vagemo is your AI travel concierge. Say where you're going, and it looks up the entry rules, checks your documents, sorts your bookings and tells you what to do, and by when.</p>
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
    </div>
  );
}

function Legwork() {
  const asks = [
    ["Do I need a visa?", "It looks up entry rules for your passports, how long you can stay and when to apply, and links the official source."],
    ["Are my documents in order?", "It checks your passport's expiry date and your Schengen days against every stay you've planned."],
    ["Where did that booking go?", "Claude can turn a confirmation email into a draft booking, matched to the right trip. You check it and confirm."],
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

function Claude() {
  return (
    <section className="night" id="claude">
      <div className="cols">
        <div>
          <h2>Plan a trip by talking about it</h2>
          <p>Connect Claude, Anthropic's AI assistant, and it works directly in your Vagemo plans. Ask a question, paste in an itinerary or tell it what changed.</p>
          <h3>You stay in charge</h3>
          <ul>
            <li>Bookings it reads from your emails wait as drafts until you confirm them.</li>
            <li>Changes it makes to your stays are logged, and you can undo them.</li>
            <li>Vagemo never books, pays or applies for anything. That step is always yours.</li>
          </ul>
        </div>
        <div className="chat" role="group" aria-label="Example conversation with Claude">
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
      <h2>Every trip on one timeline</h2>
      <p>This is what the AI works from, and it's a good planner in its own right. Dates can be exact, approximate or just a month, and a plan can be confirmed, tentative or only an idea.</p>
      <div className="shot lead-shot" tabIndex={0} role="group" aria-label="Screenshot of the timeline">
        <Shot name="timeline" size={[2400, 1136]} phone={[780, 1400]} alt="The timeline in Vagemo, with stays for three people from January to April and overlaps outlined in pink" />
      </div>
      <p className="muted small" style={{ marginTop: ".75rem" }}>Screenshots show made-up people and plans.</p>

      <div className="pair">
        <div>
          <h3>Overlaps, found for you</h3>
          <p>When you and someone you follow will be in the same place, or near enough, Vagemo lists the dates and can email you. You choose how near counts, and whether to hear straight away or weekly.</p>
        </div>
        <div><Shot name="overlaps" size={[1376, 666]} phone={[716, 748]} alt="Two overlaps with Tomas: in January and February in Lisbon, and in June in Athens" /></div>
      </div>

      <div className="pair flip">
        <div>
          <h3>The whole year on a map</h3>
          <p>See where everyone is headed. Flight paths join each person's stays in date order, and dotted ones lead to plans that aren't firm yet. Press play and watch the year go by.</p>
        </div>
        <div className="shot"><Shot name="map" size={[2400, 1600]} phone={[780, 1400]} alt="A world map with pins and flight paths for three people's stays, and the list of stays beside it" /></div>
      </div>

      <div className="pair">
        <div>
          <h3>Bookings and budgets with the trip</h3>
          <p>Group stays into a trip and keep its flights, trains, lodging and spending together, in any currency. Share a cost and see who owes whom.</p>
        </div>
        <div className="shot"><Shot name="trip" size={[1440, 1275]} phone={[780, 1722]} alt="A trip's flight, flat and train bookings, with its budget and spending" /></div>
      </div>

      <p className="feed">Vagemo also feeds your calendar: subscribe from Google Calendar, Apple Calendar or Outlook with a private link.</p>
    </section>
  );
}

function Explore() {
  return (
    <section className="tint" id="explore">
      <h2>Not decided yet? Try each version of the year</h2>
      <p>June and July are open: Italy, Spain, or Colombia? Keep them as options instead of cluttering your plans. Each one branches off your line and joins it again at the next thing that's fixed, so you can see the whole year as if you had chosen it.</p>
      <LinesDemo />
      <div className="trio">
        <div><h3>Compared on what matters to you</h3><p>Say what counts, from must have to skip: getting around without a car, hiking nearby, easy remote work. Options are set side by side on each, in words, with no made-up scores.</p></div>
        <div><h3>Checked before you choose</h3><p>Each option is counted as if it were real: nights, distance, Schengen days, clashes, and which friends you'd meet. The best order of stops is worked out for you.</p></div>
        <div><h3>Nothing is lost</h3><p>Choose one and it becomes normal stays. The others are set aside and can be brought back, and every version of the plan is kept, so you can look back or restore one.</p></div>
      </div>
      <div className="pair">
        <div>
          <h3>Travel lines</h3>
          <p>A new way to read a year: every person is a line, every place a station. Lines run together when you're in the same place, and split where a choice is still open.</p>
        </div>
        <div className="shot"><Shot name="lines" size={[2400, 1500]} phone={[780, 1400]} alt="Travel lines for three people: coloured lines through stations, meeting where stays overlap and branching for an undecided summer" /></div>
      </div>
    </section>
  );
}

function Together() {
  return (
    <section id="together">
      <div className="pair flip" style={{ marginTop: 0 }}>
        <div>
          <h2>Plan a trip together</h2>
          <p>Turn a trip into a group trip and invite the others. Everyone sees the same route, and each person can join for all of it or only a part.</p>
          <ul className="ticks">
            <li><b>Tasks</b> with a name and a date, which show up on that person's own to-do list.</li>
            <li><b>Ideas and votes</b>, so the group can settle where to go next.</li>
            <li><b>Bookings</b> shared with the group, and who still has no flight or bed.</li>
            <li><b>Budgets</b> that stay private unless you share yours.</li>
            <li><b>One feed</b> for messages and changes, instead of a chat nobody can find things in.</li>
          </ul>
          <p className="muted small">Starting a group trip is part of Plus. Joining one is free.</p>
        </div>
        <div className="shot"><Shot name="group" size={[2400, 1600]} phone={[780, 1400]} alt="A group trip with its members, route, tasks and feed" /></div>
      </div>
    </section>
  );
}

function Sharing() {
  return (
    <section className="tint">
      <h2>You choose who sees what</h2>
      <p>New stays are private until you share them. People ask to follow you, and you pick how much each one sees. Here is one stay at each level:</p>
      <dl className="levels">
        <div><dt>Busy</dt><dd className="busy">Away, 8 Jan to 12 Feb</dd></div>
        <div><dt>Location</dt><dd>Lisbon, 8 Jan to 12 Feb</dd></div>
        <div><dt>Details</dt><dd>Lisbon flat, 8 Jan to 12 Feb, with the surf weekend on 23 Jan</dd></div>
        <div><dt>Full</dt><dd>All of that, plus your notes and bookings</dd></div>
      </dl>
      <p>Options you're still weighing up are never shown to followers, and they don't set off overlap emails.</p>
      <h3 style={{ marginTop: "2.5rem" }}>What the AI sees</h3>
      <p>When Vagemo researches your trips, it sends the AI your places and dates, nationalities, passport expiry month, interests and to-do titles. It leaves out your name, notes, bookings, spending and other people's plans. If you connect Claude yourself, you choose whether it can see bookings and money.</p>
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
            <li>To-do list with Schengen and passport checks</li>
          </ul>
        </div>
        <div className="featured">
          <h3>Plus</h3>
          <Price plan="plus" yearly={yearly} />
          <ul>
            <li>Everything in Free</li>
            <li>AI research for your trips, with sources</li>
            <li>Planning by chat with Claude</li>
            <li>Start group trips: shared route, tasks and feed</li>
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
    ["done", "Working today", ["Planning and trip research through Claude", "Booking emails turned into drafts", "Schengen and passport checks", "Timeline, map, travel lines, overlaps and sharing", "Undecided plans with options and history", "Group trips", "Trips, bookings and budgets"]],
    ["next", "Next", ["Research that runs by itself, every week and when your plans change", "Sign-up for everyone", "An assistant in the app and in group trips", "An iPhone app, then Android"]],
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

function Join() {
  return (
    <section className="join" id="join">
      <div className="cols">
        <div>
          <h2>Join the waiting list</h2>
          <p>Leave your email and we'll write when sign-up opens, plus an occasional newsletter about what's new.</p>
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
        <Legwork />
        <Claude />
        <Features />
        <Explore />
        <Together />
        <Sharing />
        <Pricing />
        <Roadmap />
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
