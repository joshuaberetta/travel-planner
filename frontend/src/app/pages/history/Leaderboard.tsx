/* The leaderboard: how much of the world you've covered, beside the friends who
   share their history with you and, as a position only, everyone on the site.
   A picture of it can be posted as a story. */
import { useMemo, useState } from "react";
import { Back } from "@/components/bits";
import { ShareCard } from "@/components/ShareCard";
import { INK } from "@/lib/sharecard";
import { T, t, tn } from "../../../i18n";

export const wide = true;

type Key = "world" | "countries" | "continents" | "capitals" | "lived";
interface Standing { position: number; of: number }
interface Metric { key: Key; label: string; value: number; shown: string; all: Standing | null; friends: Standing | null; tier: string; tier_label: string }
interface Row { name: string; username: string; colour: string; me: boolean; world: number; world_shown: string; countries: number; continents: number; capitals: number; lived: number }
interface Props {
  score: Record<Key, number>; metrics: Metric[]; people: Row[];
  badge: { metric: Key; tier: string; text: string } | null;
  field: number | null; min_field: number;
  totals: { countries: number; capitals: number; continents: number };
  been: Record<string, string>; off_map: Record<string, [number, number]>;
  sharing: boolean; quiet: number; urls: { history: string; people: string };
}

export default function Leaderboard({ score, metrics, people, badge, field, min_field, totals, been, off_map, sharing, quiet, urls }: Props) {
  const [by, setBy] = useState<Key>("world");
  const rows = useMemo(() => [...people].sort((a, b) => b[by] - a[by] || b.world - a.world || a.name.localeCompare(b.name)), [people, by]);
  // People level with each other share the better position.
  const position = (row: Row) => 1 + rows.filter((r) => r[by] > row[by]).length;
  const world = metrics.find((m) => m.key === "world")!;
  const empty = score.countries === 0;
  const out = (key: Key) => (key === "countries" ? `/${totals.countries}` : key === "capitals" ? `/${totals.capitals}` : key === "continents" ? `/${totals.continents}` : "");

  // The picture to post: the map, the numbers, and the best thing to say about them.
  const card = () => ({
    kicker: badge ? badge.text : t("My travel map"),
    title: t("{percent} of the world covered", { percent: world.shown }),
    numbers: [
      [String(score.countries), tn("country", "countries", score.countries)],
      [String(score.continents), tn("continent", "continents", score.continents)],
      [String(score.capitals), tn("capital city", "capital cities", score.capitals)],
    ] as [string, string][],
    fills: Object.fromEntries(Object.entries(been).map(([code, status]) => [code, status === "lived" ? INK.lived : INK.been])),
    offMap: off_map,
    legend: score.lived ? [[INK.been, t("Been")], [INK.lived, t("Lived")]] as [string, string][] : undefined,
    items: [
      ...(score.lived ? [tn("{n} country lived in", "{n} countries lived in", score.lived)] : []),
      ...(world.all ? [t("#{position} of {of} travellers", { ...world.all })] : []),
    ],
    more: (n: number) => t("and {n} more", { n }),
  });

  return (
    <div className="been leaderboard">
      <Back href={urls.history}>{t("Where you've been")}</Back>
      <div className="page-head">
        <h1>{t("Leaderboard")}</h1>
        <div className="actions">{!empty && <ShareCard filename="my-travel-standing" build={card} />}</div>
      </div>
      <p className="lede">
        {empty ? <T text="Nothing to rank yet. Tick the countries you've been to on <a>Where you've been</a>." a={<a href={urls.history} />} />
          : badge ? <><span className="pill standing">{badge.text}</span>{" "}{t("Big countries count for more: World covered is the share of the world's land in the countries you've been to. Where you've been counts countries instead.")}</>
          : t("Big countries count for more: World covered is the share of the world's land in the countries you've been to. Where you've been counts countries instead.")}
      </p>

      <ul className="lb-metrics">
        {metrics.map((m) => (
          <li key={m.key}>
            <button type="button" className={`card lb-metric${by === m.key ? " on" : ""}`} aria-pressed={by === m.key} onClick={() => setBy(m.key)}>
              <strong>{m.shown}<small>{out(m.key)}</small></strong>
              <span>{m.label}</span>
              {m.tier_label && <em className="pill standing">{m.tier_label}</em>}
              {m.friends && <em className="muted small">{t("#{position} of {of} among friends", { ...m.friends })}</em>}
              {m.all && <em className="muted small">{t("#{position} of {of} travellers", { ...m.all })}</em>}
            </button>
          </li>
        ))}
      </ul>

      <section>
        <h2>{t("You and your friends")}</h2>
        {rows.length > 1 ? (
          <div className="table-scroll">
            <table className="stays lb-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>{t("Who")}</th>
                  {metrics.map((m) => (
                    <th key={m.key} className={by === m.key ? "on" : ""} aria-sort={by === m.key ? "descending" : undefined}>
                      <button type="button" className="link" onClick={() => setBy(m.key)}>{m.label}</button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.username} className={r.me ? "me" : ""}>
                    <td>{position(r)}</td>
                    <td><span className="avatar" style={{ background: r.colour }}>{r.name[0]}</span>{" "}{r.me ? <b>{t("You")}</b> : <a href={`/been/with/${r.username}/`}>{r.name}</a>}</td>
                    <td className={by === "world" ? "on" : ""}>{r.world_shown}</td>
                    <td className={by === "countries" ? "on" : ""}>{r.countries}</td>
                    <td className={by === "continents" ? "on" : ""}>{r.continents}</td>
                    <td className={by === "capitals" ? "on" : ""}>{r.capitals}</td>
                    <td className={by === "lived" ? "on" : ""}>{r.lived}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted">
            {t("Nobody to rank beside yet.")}{" "}{quiet > 0
              ? tn("{n} person you follow hasn't shared their travel history.", "{n} people you follow haven't shared their travel history.", quiet)
              : <T text="Follow people on <a>People</a>, and ask them to share where they've been." a={<a href={urls.people} />} />}
          </p>
        )}
      </section>

      <p className="muted small lb-note">
        {t("Friends are the people who share their travel history with you.")}{" "}
        {sharing ? t("You share yours, so you are on their boards too.") : t("You keep yours to yourself, so you are on nobody else's board.")}{" "}
        {field
          ? tn("Everyone else is only counted, never named: {n} traveller in all.", "Everyone else is only counted, never named: {n} travellers in all.", field)
          : t("A position among all travellers shows once {n} people have a travel history. Nobody outside your friends is ever named.", { n: min_field })}
      </p>
    </div>
  );
}
