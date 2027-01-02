/* The first steps of a new account: the same list on the welcome page and on
   Home, ticked off as they are done (travel/dashboard.py, first_steps). */
import { t } from "../../i18n";

export interface Step { done: boolean; title: string; text: string; url: string }

export function FirstSteps({ steps }: { steps: Step[] }) {
  return (
    <section className="card first-steps" aria-labelledby="first-steps">
      <h2 id="first-steps">{t("Three things to start with")}</h2>
      <ol>
        {steps.map((s) => (
          <li key={s.title} className={s.done ? "done" : undefined}>
            <span className="mark" aria-hidden="true">{s.done ? "✓" : ""}</span>
            <div>
              {s.done ? <strong>{s.title}</strong> : <a href={s.url}><strong>{s.title}</strong></a>}
              {s.done && <span className="sr"> ({t("done")})</span>}
              <p className="muted small">{s.text}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
