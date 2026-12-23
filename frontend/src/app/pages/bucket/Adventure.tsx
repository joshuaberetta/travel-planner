/* One adventure: what it is, who would join, where it could fit, and the
   step from an idea to a trip. */
import { useRef, useState } from "react";
import { around, Avatar, type Card, joining, length, Months, type Who } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { Back, Out, PageHead, Prose } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { T, t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Props {
  adventure: Card; audience: number; invitable: Who[]; group_trips: boolean;
  urls: { back: string; edit: string; delete: string; timeline: string; ideas: string; people: string };
}

export default function Adventure({ adventure: a, audience, invitable, group_trips, urls }: Props) {
  const yes = joining(a);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const planning = useRef<HTMLElement>(null);
  const use = (s: string, e: string) => { setStart(s); setEnd(e); planning.current?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  const status = { invited: t("Asked, no answer yet"), in: t("Would join"), declined: t("Not this one") };

  return (
    <div className="bucket bl-one">
      <Back href={urls.back}>{t("Bucket list")}</Back>
      <PageHead title={a.title}>
        {a.own && <>
          <a className="button secondary" href={urls.edit}><Icon name="edit" /> {t("Edit")}</a>
          {a.status === "done"
            ? <PostButton to="" data={{ do: "reopen" }} className="button secondary">{t("Not done after all")}</PostButton>
            : <PostButton to="" data={{ do: "done" }} className="button secondary"><Icon name="tick" /> {t("Done it")}</PostButton>}
        </>}
      </PageHead>

      <div className="card">
        {!a.own && <p className="bl-by"><Avatar who={a.owner} /><span className="small">{t("On {name}'s bucket list", { name: a.owner.name })}</span></p>}
        <p className="bl-meta">
          {a.place && <span><Icon name="pin" />{a.place.name}</span>}
          {length(a) && <span>{length(a)}</span>}
          {a.status === "done" && <span className="bl-tag open">{t("Done##adventure")}</span>}
          {a.status === "planned" && <span className="bl-tag open">{t("Being planned")}</span>}
          {a.own && <span className={a.open ? "bl-tag open" : "bl-tag"}>{a.open ? t("Open to friends") : t("Only you")}</span>}
        </p>
        <Months months={a.months} />
        <Prose text={a.notes} links />
        {a.link && <p className="small"><Out href={a.link}>{a.link}</Out></p>}
        {a.own && a.open && (
          <p className="muted small">
            {audience === 0 ? t("Nobody follows you at Location level or above yet, so nobody else sees this.")
              : tn("Seen by the {n} person you let follow you at Location level or above.", "Seen by the {n} people you let follow you at Location level or above.", audience)}
          </p>
        )}
      </div>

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
          ) : <p className="muted">{t("No open stretch in the next two years that's long enough in the right months.")}</p>}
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
