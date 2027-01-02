/* Travel partners: who they are, what is edited together, and asking someone. */
import "../../../styles/together.css";
import { Back, here } from "@/components/bits";
import { costsNote } from "@/components/Together";
import { Form, PostButton } from "@/lib/router";
import { t, T } from "../../../i18n";

interface Item { kind: string; id: number; label: string; dates: string; url: string; suggested?: boolean }
interface Partner { id: number; name: string; mine: Item[]; theirs: Item[]; new_on: boolean; choose: string }
interface One { id: number; label: string; dates: string }
interface Person { id: number; name: string }
interface Props {
  partners: Partner[]; asked_me: Person[]; asked: Person[]; can_ask: Person[];
  doubles: { partner: number; name: string; mine: One; theirs: One }[];
  merges: { id: number; name: string; by_me: boolean; keep_mine: boolean; keep: One; drop: One }[];
  act: string;
}

const Dates = ({ item }: { item: { dates: string } }) => (item.dates ? <span className="muted small"> {item.dates}</span> : null);

function PartnerCard({ p, act }: { p: Partner; act: string }) {
  return (
    <section className="card partner">
      <div className="card-head">
        <h2><bdi>{p.name}</bdi></h2>
        <PostButton to={act} data={{ do: "end", id: p.id }} className="link danger" danger
          confirm={t("Stop being travel partners with {name}? It ends at once for both of you. Each keeps what they own, and what one added to the other's stays remains there. They aren't told.", { name: p.name })}>{t("End")}</PostButton>
      </div>
      <h3>{t("Yours, which {name} can edit", { name: p.name })}</h3>
      {p.mine.length ? (
        <ul className="plain">
          {p.mine.map((i) => (
            <li key={`${i.kind}${i.id}`}>
              <span><a href={i.url}><bdi>{i.label}</bdi></a><Dates item={i} />{i.suggested && <span className="small"> · {t("they suggest deleting it")}</span>}</span>
              <PostButton to={act} data={{ do: "stop", id: p.id, kind: i.kind, item: i.id }} className="link"
                confirm={t("Stop editing this together? {name} can't see or change it any more by being your partner. What they added stays here.", { name: p.name })}>{t("Stop")}</PostButton>
            </li>
          ))}
        </ul>
      ) : <p className="muted small">{t("Nothing yet: {name} sees and edits nothing of yours.", { name: p.name })}</p>}
      <p><a className="button secondary small" href={p.choose}>{t("Choose stays and trips")}</a></p>
      <label className="new-together">
        <input type="checkbox" defaultChecked={p.new_on} onChange={(ev) => ev.currentTarget.form?.requestSubmit()} form={`new-${p.id}`} name="on" value="1" />
        <span>{t("My new stays with both of us on them are edited together")} <small className="muted">{t("Never one that only you see.")}</small></span>
      </label>
      <Form id={`new-${p.id}`} action={act} keepScroll hidden>
        <input type="hidden" name="do" value="new" /><input type="hidden" name="id" value={p.id} />
      </Form>
      {p.theirs.length > 0 && (
        <>
          <h3>{t("Theirs, which you can edit")}</h3>
          <ul className="plain">{p.theirs.map((i) => <li key={`${i.kind}${i.id}`}><span><a href={i.url}><bdi>{i.label}</bdi></a><Dates item={i} /></span></li>)}</ul>
        </>
      )}
    </section>
  );
}

export default function Partners({ partners, asked_me, asked, can_ask, doubles, merges, act }: Props) {
  return (
    <div className="narrow partners-page">
      <Back href="/people/">{t("People")}</Back>
      <h1>{t("Travel partners")}</h1>
      <p>{t("For a couple, a family or a team: someone who edits stays and trips with you. You each choose which ones, and nothing is open until you do.")}</p>

      {asked_me.map((p) => (
        <section key={p.id} className="card highlight">
          <h2>{t("{name} asks you to be travel partners", { name: p.name })}</h2>
          <p className="muted small">{t("Accepting opens nothing by itself. Each of you then chooses what the other can edit.")}</p>
          <div className="actions">
            <PostButton to={act} data={{ do: "accept", id: p.id }} className="button">{t("Accept")}</PostButton>
            <PostButton to={act} data={{ do: "decline", id: p.id }} className="button secondary">{t("Decline")}</PostButton>
          </div>
        </section>
      ))}

      {merges.map((m) => (
        <section key={m.id} className="card highlight">
          <h2>{m.by_me ? t("Waiting for {name}: one shared stay", { name: m.name }) : t("{name} suggests one shared stay", { name: m.name })}</h2>
          <p>
            {m.keep_mine ? t("Your stay is kept:") : t("{name}'s stay is kept:", { name: m.name })} <strong><bdi>{m.keep.label}</bdi></strong><Dates item={m.keep} /><br />
            {m.keep_mine ? t("{name}'s is deleted:", { name: m.name }) : t("Yours is deleted:")} <bdi>{m.drop.label}</bdi><Dates item={m.drop} />
          </p>
          <p className="muted small">{t("The kept stay is edited together and has you both on it. Events are copied to it first, notes become their writer's “Just for me” note, and bookings and costs stay with whoever has them. The deleted stay can be put back from Recent changes.")}</p>
          <div className="actions">
            {!m.by_me && <PostButton to={act} data={{ do: "agree", id: m.id }} className="button" confirm={t("Keep one shared stay? The other one is deleted.")}>{t("Agree")}</PostButton>}
            <PostButton to={act} data={{ do: "two", id: m.id }} className="button secondary">{m.by_me ? t("Take this back") : t("Keep both")}</PostButton>
          </div>
        </section>
      ))}

      {partners.map((p) => <PartnerCard key={p.id} p={p} act={act} />)}

      {doubles.map((d) => (
        <section key={`${d.mine.id}-${d.theirs.id}`} className="card">
          <h2>{t("You and {name} both have this journey", { name: d.name })}</h2>
          <p>{t("Yours:")} <bdi>{d.mine.label}</bdi><Dates item={d.mine} /><br />{t("Theirs:")} <bdi>{d.theirs.label}</bdi><Dates item={d.theirs} /></p>
          <p className="muted small">{t("You can suggest keeping one that you both edit. Nothing changes until {name} agrees.", { name: d.name })}</p>
          <div className="actions">
            <PostButton to={act} data={{ do: "one", id: d.partner, keep: d.mine.id, drop: d.theirs.id }} className="button secondary small">{t("Suggest keeping mine")}</PostButton>
            <PostButton to={act} data={{ do: "one", id: d.partner, keep: d.theirs.id, drop: d.mine.id }} className="button secondary small">{t("Suggest keeping theirs")}</PostButton>
          </div>
        </section>
      ))}

      <section className="card">
        <h2>{t("Ask someone to be your travel partner")}</h2>
        {can_ask.length ? (
          <Form action={act} className="inline-form" keepScroll>
            <input type="hidden" name="do" value="ask" />
            <select name="who" aria-label={t("Travel partner")} required defaultValue="">
              <option value="" disabled>{t("Choose someone")}</option>
              {can_ask.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <button type="submit" className="button">{t("Send the request")}</button>
          </Form>
        ) : <p className="muted">{t("Nobody to ask yet.")}</p>}
        <p className="muted small"><T text="You can ask people who follow you or whom you follow. <a>People</a> is where you connect with someone." a={<a href="/people/" />} /></p>
        {asked.map((p) => (
          <p key={p.id}>{t("Waiting for {name}.", { name: p.name })}{" "}<PostButton to={act} data={{ do: "end", id: p.id, next: here() }} className="link">{t("Take this back")}</PostButton></p>
        ))}
      </section>

      <section>
        <h2>{t("How it works")}</h2>
        <ul>
          <li>{t("A partner can change the place, dates, title, status, notes, people and events of what you edit together, and add bookings. Only you can delete it or change who sees it.")}</li>
          <li>{costsNote()}</li>
          <li>{t("It is separate from following: a partner sees what is edited together, even without following you, and nothing else.")}</li>
          <li><T text="Every change says who made it, in <a>Recent changes</a>, where you can undo it." a={<a href="/profile/#changes" />} /></li>
          <li>{t("Either of you can end it at any time.")}</li>
        </ul>
      </section>
    </div>
  );
}
