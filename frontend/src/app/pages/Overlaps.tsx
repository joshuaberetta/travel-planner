/* Overlaps: where you and people you follow cross paths, and people you know
   where you're going. */
import { Dot, Linked, type LinkRef, PageHead, type PersonRef } from "@/components/bits";
import { KnownMatches, type KnownMatch } from "@/components/Known";
import { T, t } from "../../i18n";

interface Overlap {
  id: number; kind: string; kind_label: string; possible: boolean; new: boolean; month: string; when: string; distance: string;
  mine: LinkRef & { dates: string }; theirs: LinkRef & { dates: string }; unseen?: "private" | "level";
}
interface Friend { person: PersonRef; overlaps: Overlap[]; reach_out?: string; mailto?: string; contact?: boolean }
interface Props {
  friends: Friend[];
  together: { id: number; person: PersonRef; label: string; dates: string }[];
  known_trips: { stay: LinkRef & { dates: string }; matches: KnownMatch[] }[];
  urls: { timeline: string; profile: string; people: string };
}

export default function Overlaps({ friends, together, known_trips, urls }: Props) {
  return (
    <>
      <PageHead title={t("Overlaps")}><a className="button secondary" href={urls.timeline}>{t("Show on timeline")}</a></PageHead>
      <p className="muted">
        <T text="When you and people you follow, or contacts whose plans you keep, are in the same place at the same time, or nearly. For people you follow it only uses what they let you see. Distance is set on your <a>profile</a>." a={<a href={urls.profile} />} />
      </p>

      {friends.length > 0 && known_trips.length > 0 && <h2>{t("Travelling there too")}</h2>}
      {friends.map((f) => {
        const months = [...new Set(f.overlaps.map((o) => o.month))];
        return (
          <section className="card overlap-friend" key={f.person.id}>
            <div className="card-head">
              <h2><Dot colour={f.person.colour} />{f.person.name}</h2>
              <div className="reach">
                {f.mailto && <a className="button small" href={f.mailto} data-native>{t("Email")}</a>}
                {f.reach_out && <span className="small">{t("Reach out:")}{" "}<Linked text={f.reach_out} /></span>}
                {!f.mailto && !f.reach_out && <span className="muted small">{f.contact ? t("No way to reach them noted yet") : t("No contact details shared")}</span>}
              </div>
            </div>
            {months.map((month) => (
              <div key={month}>
                <h3 className="month">{month}</h3>
                <ul className="overlaps">
                  {f.overlaps.filter((o) => o.month === month).map((o) => (
                    <li key={o.id} className={`kind-${o.kind}`}>
                      <div>
                        <span className="pill kind">{o.kind_label}</span>
                        {o.possible && <> <span className="pill possible" title={t("A stay is tentative, an idea, or has rough dates")}>{t("possible")}</span></>}
                        {o.new && <> <span className="pill new">{t("new")}</span></>}
                      </div>
                      <div><strong>{o.when}</strong> <span className="muted small">{o.distance}</span></div>
                      <div className="small">
                        <T text="You: <a>{label}</a> ({dates}) · {name}: <a2>{label2}</a2> ({dates2})" a={<a href={o.mine.url} />} label={o.mine.label} dates={o.mine.dates} name={f.person.name} a2={<a href={o.theirs.url} />} label2={o.theirs.label} dates2={o.theirs.dates} />
                      </div>
                      {o.unseen && (
                        <div className="muted small">
                          {o.unseen === "private"
                            ? <T text="{name} doesn't see this: your stay is set to “Only me”. <a>Change who sees it</a>." name={f.person.name} a={<a href={`${o.mine.url}edit/`} />} />
                            : t("{name} doesn't see this: they don't follow you, or see only that you're busy.", { name: f.person.name })}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </section>
        );
      })}
      {friends.length === 0 && (
        <div className="card">
          <p>{t("No overlaps with friends yet. They show up when someone you follow plans a stay near yours, and lets you see it at Location level or above.")}</p>
          <p><a href={urls.people}>{t("Follow someone")}</a></p>
        </div>
      )}

      {known_trips.length > 0 && (
        <>
          <h2>{t("Based where you're going")}</h2>
          <p className="muted small">{t("From your private notes on where people live, with a note when their own travel takes them away then. Only you see this.")}</p>
          {known_trips.map((trip) => (
            <section className="card" key={trip.stay.url}>
              <h3><a href={trip.stay.url}>{trip.stay.label}</a> <span className="muted small">{trip.stay.dates}</span></h3>
              <KnownMatches list={trip.matches} />
            </section>
          ))}
        </>
      )}

      {together.length > 0 && (
        <details className="card together">
          <summary><T text="Trips you're on together ({count})" count={together.length} /></summary>
          <ul className="overlaps">
            {together.map((o) => <li key={o.id}><Dot colour={o.person.colour} />{o.person.name} · {o.label} · {o.dates}</li>)}
          </ul>
        </details>
      )}
    </>
  );
}
