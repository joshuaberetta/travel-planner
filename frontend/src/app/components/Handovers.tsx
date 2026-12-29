/* Today and tomorrow: what each booking asks of you, in the order it happens.
   Returning a hire and checking out stand beside picking up and checking in. */
import { Prose } from "./bits";
import { t } from "../../i18n";

export interface HandoverItem {
  id: string; action: string; action_label: string; kind: string; time: string; until?: string; zone: string; from: boolean;
  passed: boolean; late: boolean; name: string; provider?: string; place: string; notes: string; extra: string[]; phone: string; url: string;
}
export interface HandoverDay { day: "today" | "tomorrow"; label: string; date: string; items: HandoverItem[] }

export function Handovers({ days }: { days?: HandoverDay[] }) {
  if (!days?.length) return null;
  return (
    <section className="card handovers" aria-label={t("Today and tomorrow")}>
      <h2>{t("Today and tomorrow")}</h2>
      {days.map((d) => (
        <div key={d.day} className="handover-day">
          <h3>{d.label} <span className="muted">{d.date}</span></h3>
          <ul>
            {d.items.map((h) => (
              <li key={h.id} data-opens={h.url} className={`handover handover-${h.action}${h.passed ? " passed" : ""}`}>
                <div className="handover-when">
                  <strong>{h.action_label}</strong>{" "}
                  <span className="time">{h.from ? t("from {time}", { time: h.time }) : h.time}{h.until && `–${h.until}`}{h.zone && ` ${h.zone}`}</span>
                  {h.late && <> <span className="pill late">{t("time has passed")}</span></>}
                  {h.passed && !h.late && <> <span className="muted small">{t("earlier today")}</span></>}
                </div>
                <div><a href={h.url}>{h.name}</a>{h.provider && <> · {h.provider}</>}{h.place && <span className="muted"> · {h.place}</span>}
                  {h.phone && <> · <a href={`tel:${h.phone.replace(/[^+\d]/g, "")}`}>{h.phone}</a></>}</div>
                {h.extra.length > 0 && <div className="small muted">{h.extra.join(" · ")}</div>}
                <Prose text={h.notes} className="small handover-notes" />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
