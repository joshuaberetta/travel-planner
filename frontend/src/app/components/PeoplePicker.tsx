/* Whose plans to show. One button that says who, whatever the number of
   people, and a menu with the usual groups, a search and a list to tick.
   Never a button per person: that stops working at seven contacts. */
import { useState } from "react";
import type { FeedPerson } from "../types";
import { asPeople, finds, type People } from "./plansview";
import { Icon } from "./Icon";
import { Popup } from "./Popup";
import { t, tn } from "../../i18n";

/** From this many people on, there is a search. */
const SEARCH_FROM = 8;
const CHIPS = 3;

const nameOf = (p: FeedPerson) => (p.is_me ? t("You") : p.name);

/** Who is shown, in a few words: "Only you", "You and Ana", "You + 3", "Everyone (24)". */
export function sayWho(ids: Set<number>, people: FeedPerson[]): string {
  const shown = people.filter((p) => ids.has(p.id));
  const others = shown.filter((p) => !p.is_me);
  const me = others.length < shown.length;
  if (shown.length === people.length && people.length > 2) return t("Everyone ({n})", { n: people.length });
  if (!others.length) return t("Only you");
  if (others.length === 1) return me ? t("You and {name}", { name: others[0].name }) : others[0].name;
  return me ? t("You + {n}", { n: others.length }) : tn("{n} person", "{n} people", others.length);
}

export function PeoplePicker({ people, value, ids, near, onChange }: {
  /** Everyone there is to choose from, the user first, then soonest company. */
  people: FeedPerson[];
  value: People;
  /** Who `value` comes to. */
  ids: Set<number>;
  /** How many people the user will be near: no such choice without any. */
  near: number;
  onChange: (value: People) => void;
}) {
  const [q, setQ] = useState("");
  // Ticked first, as it was when the menu opened: ticking someone doesn't move them.
  const [first, setFirst] = useState(ids);
  const me = people.find((p) => p.is_me)?.id;
  const listed = [...people.filter((p) => first.has(p.id)), ...people.filter((p) => !first.has(p.id))].filter((p) => !q.trim() || finds(q, p.name));
  const pick = (id: number) => {
    const next = people.map((p) => p.id).filter((one) => (one === id ? !ids.has(one) : ids.has(one)));
    onChange(asPeople(next, people, me));
  };
  const groups: [People, string][] = [
    ["me", t("Only me")],
    ...(near ? [["near", t("People I'll be near")] as [People, string]] : []),
    ["everyone", t("Everyone")],
  ];
  const chips = ids.size === people.length ? [] : people.filter((p) => ids.has(p.id) && !p.is_me);
  return (
    <>
      <Popup className={`who${value === "me" ? "" : " on"}`} title={t("Whose plans to show")} onOpen={() => { setQ(""); setFirst(ids); }}
        label={<><Icon name="people" /><span className="cut">{sayWho(ids, people)}</span><Icon name="chevron" className="down" /></>}>
        <div className="popup-quick" role="group" aria-label={t("Whose plans to show")}>
          {groups.map(([group, label]) => (
            <button key={String(group)} type="button" className={`chip${value === group ? " on" : ""}`} aria-pressed={value === group} onClick={() => onChange(group)}>{label}</button>
          ))}
        </div>
        {people.length >= SEARCH_FROM && (
          <input type="search" className="popup-search" data-focus value={q} placeholder={t("Search people…")} aria-label={t("Search people by name")} onChange={(ev) => setQ(ev.target.value)} />
        )}
        <ul className="popup-list">
          {listed.map((p) => (
            <li key={p.id}>
              <label>
                <input type="checkbox" checked={ids.has(p.id)} onChange={() => pick(p.id)} />
                <span className="dot" style={{ background: p.colour }} aria-hidden="true" />
                <span>{nameOf(p)}</span>
              </label>
            </li>
          ))}
        </ul>
        {listed.length === 0 && <p className="muted small">{t("Nobody by that name.")}</p>}
      </Popup>
      {chips.length > 0 && (
        <span className="who-chips">
          {chips.slice(0, CHIPS).map((p) => (
            <button key={p.id} type="button" className="chip small" aria-label={t("Leave out {name}", { name: p.name })} onClick={() => pick(p.id)}>
              <span className="dot" style={{ background: p.colour }} />{p.name}<Icon name="close" />
            </button>
          ))}
          {chips.length > CHIPS && <span className="muted small">+{chips.length - CHIPS}</span>}
        </span>
      )}
    </>
  );
}

/** One person, or everyone: the menu with a search in place of a row of names. */
export function OnePerson({ people, value, all, title, onChange }: {
  people: { key: string; name: string; colour: string; count?: number }[];
  value: string | null; all: string; title: string; onChange: (key: string | null) => void;
}) {
  const [q, setQ] = useState("");
  const [shut, setShut] = useState(0);
  const picked = people.find((p) => p.key === value);
  // Choosing is all there is to do here: it closes the menu.
  const choose = (key: string | null) => { onChange(key); setShut(shut + 1); };
  const listed = people.filter((p) => !q.trim() || finds(q, p.name));
  return (
    <div className="one-person">
      <Popup key={shut} back={shut > 0} className={`who${picked ? " on" : ""}`} title={title} onOpen={() => setQ("")}
        label={<>{picked ? <span className="dot" style={{ background: picked.colour }} /> : <Icon name="people" />}<span className="cut">{picked?.name ?? `${all} (${people.length})`}</span><Icon name="chevron" className="down" /></>}>
        {people.length >= SEARCH_FROM && (
          <input type="search" className="popup-search" data-focus value={q} placeholder={t("Search people…")} aria-label={t("Search people by name")} onChange={(ev) => setQ(ev.target.value)} />
        )}
        <ul className="popup-list">
          {!q.trim() && <li><button type="button" aria-pressed={!picked} onClick={() => choose(null)}>{all}</button></li>}
          {listed.map((p) => (
            <li key={p.key}>
              <button type="button" aria-pressed={p.key === value} onClick={() => choose(p.key)}>
                <span className="dot" style={{ background: p.colour }} aria-hidden="true" /><span>{p.name}</span>{p.count !== undefined && <span className="muted small">{p.count}</span>}
              </button>
            </li>
          ))}
        </ul>
        {listed.length === 0 && <p className="muted small">{t("Nobody by that name.")}</p>}
      </Popup>
    </div>
  );
}
