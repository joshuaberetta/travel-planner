/* Two people's travel history side by side: what they share, what each could
   show the other, and how much of the world they cover between them. */
import { useMemo } from "react";
import { BeenMap } from "@/components/BeenMap";
import { Back } from "@/components/bits";
import { ShareCard } from "@/components/ShareCard";
import { INK } from "@/lib/sharecard";
import type { Country, Stats } from "./History";
import { list, T, t, tn } from "../../../i18n";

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
  const words = { mine: t("only you"), theirs: t("only {name}", { name: them.name }), both: t("both of you") };
  const together = compare.together;
  const missing = together.by_continent.filter((r) => r.total && !r.places).map((r) => r.name);

  const verdict = compare.alike >= 50 ? t("You've seen much of the same world.")
    : compare.alike >= 20 ? t("Some shared ground, and plenty to tell each other.")
    : compare.both.length ? t("You've mostly been to different places.")
    : t("No country in common: between you, two different halves of the map.");

  const groups: [string, string, string[], string][] = [
    ["both", t("Both of you"), compare.both, t("Nowhere yet.")],
    ["mine", t("Only you"), compare.only_mine, t("Nowhere {name} hasn't been.", { name: them.name })],
    ["theirs", t("Only {name}", { name: them.name }), compare.only_theirs, t("Nowhere you haven't been.")],
  ];

  // The picture to post: both maps on one, and how much of the world they make together.
  const card = () => ({
    kicker: t("{name} and me", { name: them.name }),
    title: tn("{n} country between us", "{n} countries between us", together.countries),
    numbers: [
      [String(together.countries), t("countries together")],
      [`${together.percent}%`, t("of the world")],
      [String(compare.both.length), t("in common")],
    ] as [string, string][],
    fills: {
      ...Object.fromEntries(compare.only_mine.map((c) => [c, INK.been])),
      ...Object.fromEntries(compare.only_theirs.map((c) => [c, INK.theirs])),
      ...Object.fromEntries(compare.both.map((c) => [c, INK.both])),
    },
    offMap: off_map,
    legend: [[INK.both, t("Both")], [INK.been, t("Only me")], [INK.theirs, t("Only {name}", { name: them.name })]] as [string, string][],
    items: compare.both.map((c) => names[c] ?? c).sort(),
    more: (n: number) => t("and {n} more", { n }),
  });

  return (
    <div className="been">
      <Back href={back}>{t("Where you've been")}</Back>
      <div className="page-head">
        <h1><T text="You and {name}" name={them.name} /></h1>
        <div className="actions">
          <ShareCard filename="our-maps" build={card} note={t("This shows where {name} has been too. Check they're happy for it to be posted.", { name: them.name })} />
        </div>
      </div>
      <p className="lede">{verdict}</p>

      <div className="been-compare-numbers">
        <p className="card been-big"><strong>{compare.alike}%</strong><span>{t("alike")}</span><em className="muted small">{t("of everywhere either of you has been, the share you've both seen")}</em></p>
        <p className="card been-big"><strong>{together.countries}</strong><span>{t("countries together")}</span><em className="muted small">{tn("{percent}% of the world, on {n} continent", "{percent}% of the world, on {n} continents", together.continents, { percent: together.percent })}</em></p>
        <p className="card been-big"><strong>{mine.countries} · {theirs.countries}</strong><span><T text="you · {name}" name={them.name} /></span><em className="muted small"><T text="{count} in common" count={compare.both.length} /></em></p>
      </div>

      <BeenMap states={states} names={names} offMap={off_map} words={words} label={t("World map comparing where you and {name} have been", { name: them.name })}>
        <ul className="legend been-legend">
          <li><span className="swatch both" />{t("Both")}</li>
          <li><span className="swatch mine" />{t("Only you")}</li>
          <li><span className="swatch theirs" /><T text="Only {name}" name={them.name} /></li>
        </ul>
      </BeenMap>

      {missing.length > 0 && (
        <p className="muted">{t("Neither of you has been to {places} yet.", { places: list(missing, "disjunction") })}</p>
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
