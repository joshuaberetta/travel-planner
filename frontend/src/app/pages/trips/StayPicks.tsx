/* Saved stays to tick for a trip. */
export interface StayPick { id: number; label: string; dates: string; person: string; picked: boolean }

export function StayPicks({ stays }: { stays: StayPick[] }) {
  return (
    <div className="pick-list">
      {stays.map((s) => (
        <label key={s.id}>
          <input type="checkbox" name="stays" value={s.id} defaultChecked={s.picked} />{" "}
          {s.label} <span className="muted small">{s.dates}{s.person && ` · ${s.person}`}</span>
        </label>
      ))}
    </div>
  );
}
