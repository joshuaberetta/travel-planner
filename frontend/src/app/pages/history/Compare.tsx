/* Two people's travel history side by side: what they share, what each could
   show the other, and how much of the world they cover between them. */
import { useMemo } from "react";
import { BeenMap } from "@/components/BeenMap";
import { Back } from "@/components/bits";
import type { Country, Stats } from "./History";

export const wide = true;

interface Who { name: string; username: string; colour: string }
interface Props {
  countries: Country[]; continents: [string, string][]; off_map: Record<string, [number, number]>;
  me: Who; them: Who; mine: Stats; theirs: Stats; back: string;
  compare: { both: string[]; only_mine: string[]; only_theirs: string[]; alike: number; together: Stats };
}

export default function Compare({ countries, continents, off_map, them, mine, theirs, compare, back }: Props) {
  const names = useMemo(() => Object.fromEntries(countries.map((c) => [c.code, c.name])), [countries]);
  const where = useMemo(() => Object.fromEntries(countries.map((c) => [c.code, c.continent])), [countries]);
  const states = useMemo(() => ({
    ...Object.fromEntries(compare.only_mine.map((c) => [c, "mine"])),
    ...Object.fromEntries(compare.only_theirs.map((c) => [c, "theirs"])),
    ...Object.fromEntries(compare.both.map((c) => [c, "both"])),
  }), [compare]);
  const words = { mine: "only you", theirs: `only ${them.name}`, both: "both of you" };
  const t = compare.together;
  const missing = t.by_continent.filter((r) => r.total && !r.places).map((r) => r.name);

  const verdict = compare.alike >= 50 ? "You've seen much of the same world."
    : compare.alike >= 20 ? "Some shared ground, and plenty to tell each other."
    : compare.both.length ? "You've mostly been to different places."
    : "No country in common: between you, two different halves of the map.";

  const groups: [string, string, string[], string][] = [
    ["both", "Both of you", compare.both, "Nowhere yet."],
    ["mine", "Only you", compare.only_mine, `Nowhere ${them.name} hasn't been.`],
    ["theirs", `Only ${them.name}`, compare.only_theirs, "Nowhere you haven't been."],
  ];

  return (
    <div className="been">
      <Back href={back}>Where you've been</Back>
      <h1>You and {them.name}</h1>
      <p className="lede">{verdict}</p>

      <div className="been-compare-numbers">
        <p className="card been-big"><strong>{compare.alike}%</strong><span>alike</span><em className="muted small">of everywhere either of you has been, the share you've both seen</em></p>
        <p className="card been-big"><strong>{t.countries}</strong><span>countries together</span><em className="muted small">{t.percent}% of the world, on {t.continents} {t.continents === 1 ? "continent" : "continents"}</em></p>
        <p className="card been-big"><strong>{mine.countries} · {theirs.countries}</strong><span>you · {them.name}</span><em className="muted small">{compare.both.length} in common</em></p>
      </div>

      <BeenMap states={states} names={names} offMap={off_map} words={words} label={`World map comparing where you and ${them.name} have been`}>
        <ul className="legend been-legend">
          <li><span className="swatch both" />Both</li>
          <li><span className="swatch mine" />Only you</li>
          <li><span className="swatch theirs" />Only {them.name}</li>
        </ul>
      </BeenMap>

      {missing.length > 0 && (
        <p className="muted">Neither of you has been to {missing.length === 1 ? missing[0] : `${missing.slice(0, -1).join(", ")} or ${missing[missing.length - 1]}`} yet.</p>
      )}

      <div className="been-compare-lists">
        {groups.map(([key, title, codes, none]) => (
          <section className="card" key={key}>
            <h2><span className={`swatch ${key}`} />{title} <span className="muted small">{codes.length}</span></h2>
            {codes.length === 0 && <p className="muted">{none}</p>}
            {continents.map(([ck, label]) => {
              const here = codes.filter((c) => where[c] === ck).map((c) => names[c]).sort();
              return here.length ? <p key={ck}><span className="muted small">{label}</span><br />{here.join(", ")}</p> : null;
            })}
          </section>
        ))}
      </div>
    </div>
  );
}
