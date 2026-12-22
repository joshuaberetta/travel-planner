/* Overlaps: where you and people you follow cross paths, and people you know
   where you're going. */
import { Dot, Linked, type LinkRef, PageHead, type PersonRef } from "@/components/bits";
import { KnownMatches, type KnownMatch } from "@/components/Known";

interface Overlap {
  id: number; kind: string; kind_label: string; possible: boolean; new: boolean; month: string; when: string; distance: string;
  mine: LinkRef & { dates: string }; theirs: LinkRef & { dates: string };
}
interface Friend { person: PersonRef; overlaps: Overlap[]; reach_out?: string; mailto?: string }
interface Props {
  friends: Friend[];
  together: { id: number; person: PersonRef; label: string; dates: string }[];
  known_trips: { stay: LinkRef & { dates: string }; matches: KnownMatch[] }[];
  urls: { timeline: string; profile: string; people: string };
}

export default function Overlaps({ friends, together, known_trips, urls }: Props) {
  return (
    <>
      <PageHead title="Overlaps"><a className="button secondary" href={urls.timeline}>Show on timeline</a></PageHead>
      <p className="muted">
        When you and people you follow are in the same place at the same time, or nearly. Only uses what they let you see.
        Distance is set on your <a href={urls.profile}>profile</a>.
      </p>

      {friends.map((f) => {
        const months = [...new Set(f.overlaps.map((o) => o.month))];
        return (
          <section className="card overlap-friend" key={f.person.id}>
            <div className="card-head">
              <h2><Dot colour={f.person.colour} />{f.person.name}</h2>
              <div className="reach">
                {f.mailto && <a className="button small" href={f.mailto} data-native>Email</a>}
                {f.reach_out && <span className="small">Reach out: <Linked text={f.reach_out} /></span>}
                {!f.mailto && !f.reach_out && <span className="muted small">No contact details shared</span>}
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
                        {o.possible && <> <span className="pill possible" title="A stay is tentative, an idea, or has rough dates">possible</span></>}
                        {o.new && <> <span className="pill new">new</span></>}
                      </div>
                      <div><strong>{o.when}</strong> <span className="muted small">{o.distance}</span></div>
                      <div className="small">
                        You: <a href={o.mine.url}>{o.mine.label}</a> ({o.mine.dates})
                        {" "}· {f.person.name}: <a href={o.theirs.url}>{o.theirs.label}</a> ({o.theirs.dates})
                      </div>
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
          <p>No overlaps with friends yet. They show up when someone you follow plans a stay near yours, and lets you see it at Location level or above.</p>
          <p><a href={urls.people}>Follow someone</a></p>
        </div>
      )}

      {known_trips.length > 0 && (
        <>
          <h2>People you know where you're going</h2>
          <p className="muted small">From your private notes on where people are based. Only you see this.</p>
          {known_trips.map((t) => (
            <section className="card" key={t.stay.url}>
              <h3><a href={t.stay.url}>{t.stay.label}</a> <span className="muted small">{t.stay.dates}</span></h3>
              <KnownMatches list={t.matches} />
            </section>
          ))}
        </>
      )}

      {together.length > 0 && (
        <details className="card together">
          <summary>Trips you're on together ({together.length})</summary>
          <ul className="overlaps">
            {together.map((o) => <li key={o.id}><Dot colour={o.person.colour} />{o.person.name} · {o.label} · {o.dates}</li>)}
          </ul>
        </details>
      )}
    </>
  );
}
