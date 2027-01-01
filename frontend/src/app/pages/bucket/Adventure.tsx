/* One adventure: what it is, who would join, where it could fit, and the
   step from an idea to a trip. */
import { useEffect, useRef, useState } from "react";
import { around, type Assistant, Avatar, type Card, joining, length, Months, type Research, When, Usage, type Who } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { Back, Locked, Out, PageHead, Prose, Sources } from "@/components/bits";
import { LinkShare } from "@/components/LinkShare";
import { Form, PostButton, reload } from "@/lib/router";
import { T, t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Spot { id: number; title: string; city: string; country: string; kind?: string; map_link?: string }
const whereOf = (p: Spot) => (p.city && p.country ? t("{city}, {country}", { city: p.city, country: p.country }) : p.city || p.country);

function Starred({ starred: s }: { starred: NonNullable<Props["starred"]> }) {
  // Someone who doesn't use starred places yet: one line says they can.
  if (!s.on) return <p className="muted small"><T text="Have spots to use once you're there, like where to eat or where the trail starts? <a>Star a place</a>, then link it to this adventure here." a={<a href={s.url} />} /></p>;
  return (
    <section>
      <h2>{t("Starred places for it")}</h2>
      <p className="muted small"><T text="The spots to use once you're there, from <a>your starred places</a>. Linking copies nothing, and only you see the links, also when the adventure is open to friends." a={<a href={s.url} />} /></p>
      {s.linked.length > 0 && (
        <ul className="bl-spots">
          {s.linked.map((p) => (
            <li key={p.id}>
              <Icon name="star" />
              <span><b>{p.title}</b>{whereOf(p) && <span className="muted"> · {whereOf(p)}</span>}{p.kind && <span className="muted small"> · {p.kind}</span>}</span>
              <span className="bl-spot-acts small">
                {p.map_link && <Out href={p.map_link}>{t("Open in maps")}</Out>}
                <PostButton to="" data={{ do: "unstar", place: String(p.id) }} className="link" keepScroll>{t("Remove the link")}</PostButton>
              </span>
            </li>
          ))}
        </ul>
      )}
      {s.choices.length > 0 && s.linked.length < s.most ? (
        <Form className="bl-addtag" keepScroll key={s.choices.length}>
          <input type="hidden" name="do" value="star" />
          <select name="place" required defaultValue="" aria-label={t("A starred place to link")}>
            <option value="" disabled>{t("Choose a starred place")}</option>
            {s.choices.map((p) => <option key={p.id} value={p.id}>{whereOf(p) ? `${p.title} · ${whereOf(p)}` : p.title}</option>)}
          </select>
          <button type="submit" className="button secondary small">{t("Link it")}</button>
        </Form>
      ) : s.linked.length === 0 && <p className="muted small"><T text="You have no starred places yet. <a>Star one</a> and link it here." a={<a href={s.url} />} /></p>}
    </section>
  );
}

interface Props {
  adventure: Card; audience: number; invitable: Who[]; group_trips: boolean;
  /** The owner's tags on all their adventures, to pick from; the two ready-made ones. */
  my_tags: string[]; sizes: { key: "micro" | "grand"; name: string }[];
  research: Research | null; assistant: Assistant | null;
  /** The owner's starred places linked to it, and the rest of theirs to pick from. Nobody else gets this. */
  starred: { linked: Spot[]; choices: Spot[]; most: number; on: boolean; url: string } | null;
  urls: { back: string; edit: string; delete: string; timeline: string; ideas: string; people: string; pricing: string };
}

const money = (n: number, currency: string) => {
  try { return new Intl.NumberFormat(document.documentElement.lang || "en", { style: "currency", currency, maximumFractionDigits: 0 }).format(n); }
  catch { return `${n} ${currency}`; }
};

/* What the research agent found, for everyone who sees the adventure; its
   owner can ask for it (a paid feature) and take its months. */
function Found({ a, research, assistant, pricing }: { a: Card; research: Research | null; assistant: Assistant | null; pricing: string }) {
  const d = research?.data;
  // While it is going on, look again now and then.
  const pending = Boolean(research?.pending);
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => { void reload(); }, 8000);
    return () => clearInterval(timer);
  }, [pending]);
  const kinds: Record<string, string> = { tour: t("Tours"), rental: t("Rental"), guide: t("Guide"), transport: t("Transport"), permit: t("Permits"), community: t("Community"), stay: t("Lodging") };
  const days = d && (d.days_min && d.days_max && d.days_min !== d.days_max ? t("{a} to {b} days", { a: d.days_min, b: d.days_max }) : d.days_max ? tn("{n} day", "{n} days", d.days_max) : "");
  const cost = d && d.cost_currency && d.cost_high ? (d.cost_low && d.cost_low !== d.cost_high ? t("{a} to {b}", { a: money(d.cost_low, d.cost_currency), b: money(d.cost_high, d.cost_currency) }) : money(d.cost_high, d.cost_currency)) : "";
  if (!d && !assistant) return null;
  const ask = assistant && assistant.on && a.status !== "done" && (
    !assistant.has ? <Locked>{t("Research on an adventure (when to go, what it costs, who to write to) is part of Plus.")}</Locked>
      : research?.pending ? <p className="muted"><Icon name="calendar" /> {t("Research is on its way. It shows up here in a few minutes.")}</p>
        : assistant.blocked ? <p className="muted small">{assistant.blocked}</p>
          : <PostButton to="" data={{ do: "research" }} className={d ? "button secondary small" : "button secondary"}><Icon name="globe" /> {d ? t("Research it again") : t("Research this")}</PostButton>
  );
  return (
    <section>
      <h2>{t("Research")}</h2>
      <div className="card bl-research">
        {d ? (
          <>
            <Prose text={d.summary} />
            <dl className="bl-facts">
              {d.best_months.length > 0 && <div><dt>{t("Best months")}</dt><dd><Months months={d.best_months} />{d.season && <span className="small">{d.season}</span>}</dd></div>}
              {days && <div><dt>{t("How long")}</dt><dd>{days}</dd></div>}
              {(cost || d.cost_note) && <div><dt>{t("What it costs")}</dt><dd>{cost && <b>{cost}</b>} {d.cost_note && <span className="small">{d.cost_note}</span>}</dd></div>}
              {d.paperwork && <div><dt>{t("Paperwork")}</dt><dd className="small">{d.paperwork}</dd></div>}
              {d.risks && <div><dt>{t("Worth knowing")}</dt><dd className="small">{d.risks}</dd></div>}
            </dl>
            {d.steps.length > 0 && <><h3>{t("To arrange")}</h3><ol className="bl-steps">{d.steps.map((s, i) => <li key={i}>{s}</li>)}</ol></>}
            {d.contacts.length > 0 && (
              <>
                <h3>{t("Who to write to")}</h3>
                <ul className="bl-contacts">
                  {d.contacts.map((c) => <li key={c.url}>{kinds[c.kind] && <><span className="bl-tag">{kinds[c.kind]}</span> </>}<Out href={c.url}>{c.name}</Out>{c.note && <span className="muted small"> · {c.note}</span>}</li>)}
                </ul>
                <p className="muted small">{t("Found on the web, not vetted or recommended by Vagemo. Check them yourself before you pay anyone.")}</p>
              </>
            )}
            <Sources list={d.sources} />
            <p className="muted small">{research?.when && t("Researched by the assistant on {date}. It can be wrong or out of date: check the sources.", { date: research.when })}</p>
            <div className="bl-actions">
              {a.own && a.status !== "done" && d.best_months.length > 0 && <PostButton to="" data={{ do: "use_research" }} className="button secondary small">{t("Use these months")}</PostButton>}
              {ask}
            </div>
          </>
        ) : (
          <>
            <p className="muted">{t("The assistant can look into this one: the best months, what it costs, who runs or rents what, the paperwork, with sources.")}</p>
            {ask}
          </>
        )}
        {research?.error && <p className="error small">{research.error}</p>}
        {assistant?.has && assistant.on && <Usage assistant={assistant} pricing={pricing} />}
      </div>
    </section>
  );
}

/** A link to send in a chat: whoever opens it can say they'd join, making an account first if they have none. */
function InviteLink({ a }: { a: Card }) {
  const url = a.share_url;
  if (!url) {
    return (
      <div className="bl-link">
        <PostButton to="" data={{ do: "link" }} className="button secondary"><Icon name="share" />{t("Invite with a link")}</PostButton>
        <p className="muted small">{t("For WhatsApp or any chat. Whoever opens the link sees what the adventure is and can say they'd join; someone new to Vagemo makes a free account first.")}</p>
      </div>
    );
  }
  return (
    <div className="bl-link">
      <LinkShare label={t("Invite link")} url={url} title={a.title} text={t("Would you join? {title}", { title: a.title })}>
        <PostButton to="" data={{ do: "unlink" }} className="link muted">{t("Turn the link off")}</PostButton>
      </LinkShare>
      <p className="muted small">{t("Anyone with the link can see the adventure's title, place and months, and say they'd join. Turn it off and it stops working; a new one can be made later.")}</p>
    </div>
  );
}

export default function Adventure({ adventure: a, audience, invitable, group_trips, my_tags, sizes, research, assistant, starred, urls }: Props) {
  const yes = joining(a);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const planning = useRef<HTMLElement>(null);
  const use = (s: string, e: string) => { setStart(s); setEnd(e); planning.current?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  const status = { invited: t("Asked, no answer yet"), in: t("Would join"), declined: t("Not this one") };

  return (
    <div className="bucket bl-one">
      <Back href={urls.back}>{t("Adventures")}</Back>
      <PageHead title={a.title}>
        {a.own && <>
          <a className="button secondary" href={urls.edit}><Icon name="edit" /> {t("Edit")}</a>
          {a.status === "done"
            ? <PostButton to="" data={{ do: "reopen" }} className="button secondary">{t("Not done after all")}</PostButton>
            : <PostButton to="" data={{ do: "done" }} className="button secondary"><Icon name="tick" /> {t("Done it")}</PostButton>}
        </>}
      </PageHead>

      <div className="card">
        {!a.own && <p className="bl-by"><Avatar who={a.owner} /><span className="small">{t("One of {name}'s adventures", { name: a.owner.name })}</span></p>}
        <p className="bl-meta">
          {a.where && <span><Icon name="pin" />{a.where}</span>}
          {length(a) && <span>{length(a)}</span>}
          {a.status === "done" && <span className="bl-tag open">{t("Done##adventure")}</span>}
          {a.status === "planned" && <span className="bl-tag open">{t("Being planned")}</span>}
          {a.own && <span className={a.open ? "bl-tag open" : "bl-tag"}>{a.open ? t("Open to friends") : t("Only you")}</span>}
        </p>
        <When card={a} />
        {a.own && (
          <div className="bl-tags">
            <p className="bl-meta">
              {sizes.map((s) => (
                <PostButton key={s.key} to="" data={{ do: "size", size: a.size === s.key ? "" : s.key }} aria-pressed={a.size === s.key}
                  className={a.size === s.key ? "bl-group on" : "bl-group"}>{s.name}</PostButton>
              ))}
              {a.tags.map((g) => (
                <span key={g} className="bl-tag has">{g}
                  <PostButton to="" data={{ do: "untag", tag: g }} className="bl-x" aria-label={t("Take off the tag {tag}", { tag: g })}><Icon name="close" /></PostButton>
                </span>
              ))}
            </p>
            <Form className="bl-addtag" clear>
              <input type="hidden" name="do" value="tag" />
              <input name="tag" list="bl-my-tags" maxLength={30} required placeholder={t("Add a tag")} aria-label={t("Add a tag")} autoComplete="off" />
              <datalist id="bl-my-tags">{my_tags.filter((g) => !a.tags.some((h) => h.toLowerCase() === g.toLowerCase())).map((g) => <option key={g} value={g} />)}</datalist>
              <button type="submit" className="button secondary small">{t("Add")}</button>
            </Form>
            <p className="muted small">{t("Tags are yours alone. Nobody else sees them, also when the adventure is open to friends. Micro: a night or two or not even one, not expensive, little planning. Grand: the big ones.")}</p>
          </div>
        )}
        <Prose text={a.notes} />
        {a.link && <p className="small"><Out href={a.link}>{a.link}</Out></p>}
        {a.own && a.open && (
          <p className="muted small">
            {audience === 0 ? t("Nobody follows you at Location level or above yet, so nobody else sees this.")
              : tn("Seen by the {n} person you let follow you at Location level or above.", "Seen by the {n} people you let follow you at Location level or above.", audience)}
          </p>
        )}
      </div>

      <Found a={a} research={research} assistant={assistant} pricing={urls.pricing} />

      {starred && <Starred starred={starred} />}

      <section>
        <h2>{t("Who's in")}</h2>
        <div className="card">
          {a.people.length > 0 ? (
            <ul className="social-rows bl-who">
              {a.people.map((p) => (
                <li key={p.username} className="social-row">
                  <Avatar who={p} />
                  <span className="social-row-main"><b>{p.name}</b>{p.note && <span className="muted small" dir="auto">“{p.note}”</span>}</span>
                  <span className={p.status === "in" ? "small bl-yes" : "muted small"}>{status[p.status]}</span>
                  {a.own && <PostButton to="" data={{ do: "remove", person: p.id }} className="link">{t("Remove")}</PostButton>}
                </li>
              ))}
            </ul>
          ) : <p className="muted">{a.own ? t("Just you so far.") : t("Nobody has said they'd join yet.")}</p>}

          {a.own && a.status !== "done" && (invitable.length > 0 ? (
            <Form className="bl-inline" keepScroll>
              <input type="hidden" name="do" value="invite" />
              <label>{t("Ask someone along")}
                <select name="username" required defaultValue="">
                  <option value="" disabled>{t("Choose a person")}</option>
                  {invitable.map((u) => <option key={u.username} value={u.username}>{u.name}</option>)}
                </select>
              </label>
              <button type="submit" className="button secondary">{t("Ask them")}</button>
            </Form>
          ) : a.people.length === 0 && (
            <p className="muted small"><T text="You can ask along anyone you follow or who follows you. Find people on <a>People</a>." a={<a href={urls.people} />} /></p>
          ))}
          {a.own && <p className="muted small">{t("Someone you ask gets an email and sees this adventure, even while it's only yours. Everyone who sees it sees who would join.")}</p>}
          {a.own && a.status !== "done" && <InviteLink a={a} />}

          {!a.own && a.status !== "done" && (a.answer === "in" ? (
            <div className="bl-actions">
              <span className="bl-yes"><Icon name="tick" />{t("You'd join")}</span>
              <PostButton to="" data={{ do: "leave" }} className="link">{t("Take it back")}</PostButton>
            </div>
          ) : (
            <Form className="bl-inline" keepScroll>
              <input type="hidden" name="do" value="join" />
              <label>{t("A line for {name} (optional)", { name: a.owner.name })}<input name="note" maxLength={200} placeholder={t("Only after June")} /></label>
              <button type="submit" className="button">{t("I'd join")}</button>
              {a.answer === "invited" && <PostButton to="" data={{ do: "leave" }} className="link">{t("Not this one")}</PostButton>}
            </Form>
          ))}
          {!a.own && <p className="muted small">{t("Saying you'd join tells {name} by email. It books nothing and promises nothing.", { name: a.owner.name })}</p>}
        </div>
      </section>

      {a.status !== "done" && !a.trip && (
        <section>
          <h2>{a.own ? t("Where it could fit") : t("Where it could fit in your plans")}</h2>
          {a.fits.length > 0 ? (
            <ul className="bl-fits">
              {a.fits.map((f) => (
                <li key={f.start} className="card">
                  <span className="bl-fit-main"><b>{f.label}</b><span className="muted small">{tn("{n} day free", "{n} days free", f.days)} · {around(f)}</span></span>
                  {a.own && <button type="button" className="button secondary small" onClick={() => use(f.start, f.end)}>{t("Use these dates")}</button>}
                </li>
              ))}
            </ul>
          ) : a.needs_length ? <p className="muted">{t("Say about how long it would take, and open stretches that fit will show here.")} <a href={urls.edit}>{t("Add a length")}</a></p>
          : !a.days ? <p className="muted">{t("No length has been given for this one yet, so there are no dates to suggest.")}</p>
          : <p className="muted">{t("No open stretch in the next two years that's long enough in the right months.")}</p>}
          <p className="muted small">
            <T text="Open stretches between your confirmed and tentative stays, on <a>your timeline</a>, that are long enough and fall in a month that suits." a={<a href={urls.timeline} />} />{" "}
            <a href={urls.ideas}>{t("See where else is good then")}</a>
          </p>
        </section>
      )}

      {a.own && a.status !== "done" && (
        <section ref={planning}>
          <h2>{t("From idea to trip")}</h2>
          {a.trip ? (
            <div className="card bl-fit planned"><Icon name="case" /><span><T text="This is a trip now: <a>{trip}</a>. Stays, bookings and the route are planned there." a={<a href={a.trip.url} />} trip={a.trip.title} /></span></div>
          ) : (
            <Form className="card form bl-plan">
              <input type="hidden" name="do" value="plan" />
              <p className="muted small">{t("Once it firms up, make it a trip. Give dates to put a first, tentative stay on your timeline, or leave them empty and add stays later.")}</p>
              <div className="bl-inline">
                <label>{t("From")}<input type="date" name="start" value={start} onChange={(e) => setStart(e.target.value)} disabled={!a.place} /></label>
                <label>{t("To")}<input type="date" name="end" value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} disabled={!a.place} /></label>
              </div>
              {!a.place && <p className="muted small">{t("Add a place to the adventure to put it on dates.")}</p>}
              {group_trips ? (
                <label className="check">
                  <input type="checkbox" name="together" value="1" defaultChecked={yes.length > 0} />{" "}
                  {yes.length > 0
                    ? tn("Make it a group trip and invite the {n} person who would join", "Make it a group trip and invite the {n} people who would join", yes.length)
                    : t("Make it a group trip, to plan with other people")}
                </label>
              ) : <p className="muted small"><T text="Starting a group trip is part of Plus. <a>See the plans</a>" a={<a href="/pricing/" />} /></p>}
              <div className="form-actions"><button type="submit" className="button">{t("Make it a trip")}</button></div>
            </Form>
          )}
        </section>
      )}

      {a.own && <p className="bl-foot"><a className="danger" href={urls.delete}>{t("Delete this adventure")}</a></p>}
    </div>
  );
}
