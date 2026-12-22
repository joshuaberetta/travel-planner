import { Back } from "@/components/bits";
import { Priorities } from "@/components/DecideBits";
import type { Priority } from "@/components/DecideTypes";
import { Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

interface Run { id: number; started: string; status: string; ok: boolean; findings: number; briefs: number; cost: string; error: string }
interface Props {
  form: DjangoForm; runs: Run[]; blocked: string; agent_on: boolean; has_agent: boolean; research_on: boolean;
  spent: string; budget: string;
  matters?: { priorities: Priority[]; suggested: string[]; weights: [string, string][] };
}

export default function Details({ form, runs, blocked, agent_on, has_agent, research_on, spent, budget, matters }: Props) {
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
        <Fields form={form} names={["nationalities", "passport_expiry", "home_airports", "interests"]} />
        <Fields form={form} names={["travel_style", "agent_emails", "agent_research"]} />
        <div className="form-actions"><button type="submit" className="button">{t("Save")}</button></div>
      </Form>

      {matters && (
        <div id="matters" className="decide">
          <Priorities priorities={matters.priorities} suggested={matters.suggested} weights={matters.weights}>
            <p className="muted small">
              <T text="What you look for in a place. Each <a>decision</a> starts from a copy of this list and rates its options against it. Private, like everything on this page. Something like step-free access may say something about your health: it stays here, and is never sent anywhere unless the <a2>privacy page</a2> says so." a={<a href="/decide/" />} a2={<a href="/privacy/" />} />
            </p>
          </Priorities>
        </div>
      )}

      <h2>{t("Research agent")}</h2>
      <div className="card">
        {!agent_on ? (
          <p className="muted">
            {t("Not set up on this server. The checks on your to-do list (Schengen days, passport validity) still run. You can also ask your own AI assistant through the connector to research a trip and save what it finds here.")}
          </p>
        ) : !has_agent ? (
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
      </div>
    </>
  );
}
