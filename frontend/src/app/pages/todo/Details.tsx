import { Back } from "@/components/bits";
import { Priorities } from "@/components/DecideBits";
import type { Priority } from "@/components/DecideTypes";
import { Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

interface Run { id: number; started: string; status: string; ok: boolean; findings: number; briefs: number; cost: string; error: string }
interface Props {
  form: DjangoForm; passports?: { code: string; name: string; expires: string }[]; runs: Run[]; blocked: string; agent_on: boolean; has_agent: boolean; research_on: boolean;
  spent: string; budget: string;
  matters?: { priorities: Priority[]; suggested: string[]; weights: [string, string][] };
}

export default function Details({ form, passports = [], runs, blocked, agent_on, has_agent, research_on, spent, budget, matters }: Props) {
  return (
    <>
      <Back href="/todo/">{t("To do")}</Back>
      <h1>{t("Travel details")}</h1>
      <p className="lede">{t("What the checks and the research agent work from.")}</p>
      <Form action="/todo/details/" className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <p className="muted small">
          {t("Private: never shown to followers or in your calendar feed. With research on, your nationalities, passport expiry month and upcoming places and dates go to the research model (Anthropic's Claude); names, notes, bookings and other people's plans never do.")}
        </p>
        <Fields form={form} names={["nationalities", "passport_expiry"]} />
        {passports.length > 1 && (
          <fieldset className="passport-dates">
            <legend>{t("A date for each passport")}</legend>
            <p className="muted small">{t("Optional. A passport without its own date uses the one above. Dates only: never a passport number.")}</p>
            {passports.map((x) => (
              <label key={x.code}>
                <span>{x.name}</span>
                <input type="date" name={`expiry_${x.code}`} defaultValue={x.expires} />
              </label>
            ))}
          </fieldset>
        )}
        <Fields form={form} names={["home_airports", "interests"]} />
        <Fields form={form} names={agent_on ? ["travel_style", "agent_emails", "agent_research"] : ["travel_style", "agent_emails"]} />
        <div className="form-actions"><button type="submit" className="button">{t("Save")}</button></div>
      </Form>

      <p><a href="/todo/places-to-stay/">{t("Places to stay")}</a> <span className="muted small">{t("What to check about a place to stay, and what to ask it for.")}</span></p>

      {matters && (
        <div id="matters" className="decide">
          <Priorities priorities={matters.priorities} suggested={matters.suggested} weights={matters.weights}>
            <p className="muted small">
              <T text="What you look for in a place. Each <a>decision</a> starts from a copy of this list and rates its options against it. Private, like everything on this page. Something like step-free access may say something about your health: it stays here, and is never sent anywhere unless the <a2>privacy page</a2> says so." a={<a href="/decide/" />} a2={<a href="/privacy/" />} />
            </p>
          </Priorities>
        </div>
      )}

      {agent_on && <h2>{t("Research agent")}</h2>}
      {agent_on && <div className="card">
        {!has_agent ? (
          <p>
            <T text="The research agent looks up entry rules, documents and advisories for each upcoming trip, with sources, and writes place briefs. It's part of <a>Plus</a>." a={<a href="/pricing/" />} />
          </p>
        ) : (
          <>
            <p>
              {research_on ? t("On: it researches weekly, and within the hour after you change a stay.") : t("Off. Turn it on above.")}{" "}<T text="Used this month: ${spent} of ${budget}." spent={spent} budget={budget} />
            </p>
            {blocked ? <p className="muted small">{blocked}</p>
              : <PostButton to="/todo/research/" className="button secondary">{t("Research now")}</PostButton>}
            {runs.length > 0 && (
              <details className="past">
                <summary>{t("Recent runs")}</summary>
                <ul className="plain small">
                  {runs.map((r) => (
                    <li key={r.id}>
                      <span>
                        {r.started}: {r.status}{r.ok && `, ${tn("{n} finding", "{n} findings", r.findings)}, ${tn("{n} brief", "{n} briefs", r.briefs)}`} (${r.cost})
                        {r.error && <span className="muted"> {r.error}</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>}
    </>
  );
}
