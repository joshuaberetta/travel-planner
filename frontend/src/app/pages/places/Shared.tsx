/* A list of starred places, for whoever has its link. No account needed. */
import { useMemo, useState } from "react";
import { STREETS, WorldMap } from "@/components/WorldMap";
import { PostButton, useShared } from "@/lib/router";
import { t, tn } from "../../../i18n";
import { type Place, PlaceCard, pinsOf } from "./Starred";
import "../../../styles/social.css";
import "../../../styles/starred.css";

export const wide = true;

interface Props {
  list: { name: string; intro: string; by: string; places: Place[] };
  viewer: { signed_in: boolean; saved: string[]; login: string };
  urls: { starred: string };
}

export default function Shared({ list, viewer, urls }: Props) {
  const site = useShared().site;
  const [picked, setPicked] = useState<string | null>(null);
  const pins = useMemo(() => pinsOf(list.places), [list.places]);
  return (
    <div className="starred been st-shared">
      <p className="muted small">{t("Places from {name}", { name: list.by })}</p>
      <h1>{list.name}</h1>
      {list.intro && <p>{list.intro}</p>}
      {pins.length > 0 && (
        <WorldMap className="social-map st-map" closest={STREETS} group pins={pins} countries={[...new Set(list.places.map((p) => p.country))]} selected={picked}
          onSelect={(key) => { setPicked(key); if (key) document.getElementById(`place-${key}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }}
          label={t("Map of the places on this list")} />
      )}
      <p className="muted small">{tn("{n} place", "{n} places", list.places.length)}</p>
      <ul className="social-rows st-places">
        {list.places.map((p) => (
          <PlaceCard key={p.id} place={p} picked={picked === String(p.id)}>
            {viewer.signed_in && p.spot && (viewer.saved.includes(p.spot)
              ? <p className="small muted">{t("In your starred places")}</p>
              : <p className="form-actions"><PostButton to="" data={{ spot: p.spot }} className="button secondary small">{t("Save to my places")}</PostButton></p>)}
          </PlaceCard>
        ))}
      </ul>
      {viewer.signed_in
        ? viewer.saved.length > 0 && <p className="small"><a href={urls.starred}>{t("See your starred places")}</a></p>
        : <p className="small"><a href={viewer.login}>{t("Sign in to save these to your own places")}</a></p>}
      <p className="muted small">{t("Shared with {site}, a planner for where you and your friends are going.", { site: site.name })}</p>
    </div>
  );
}
