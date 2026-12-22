import { Back, plural } from "@/components/bits";
import { Priorities } from "@/components/DecideBits";
import type { Priority } from "@/components/DecideTypes";
import { Fields, FormErrors, type DjangoForm, HiddenFields } from "@/components/Form";
import { Form, PostButton } from "@/lib/router";

interface Run { id: number; started: string; status: string; ok: boolean; findings: number; briefs: number; cost: string; error: string }
interface Props {
  form: DjangoForm; runs: Run[]; blocked: string; agent_on: boolean; has_agent: boolean; research_on: boolean;
  spent: string; budget: string;
  matters?: { priorities: Priority[]; suggested: string[]; weights: [string, string][] };
}

export default function Details({ form, runs, blocked, agent_on, has_agent, research_on, spent, budget, matters }: Props) {
  return (
    <>
      <Back href="/todo/">To do</Back>
      <h1>Travel details</h1>
      <p className="lede">What the checks and the research agent work from.</p>
      <Form action="/todo/details/" className="card form">
        <FormErrors form={form} />
        <HiddenFields form={form} />
        <p className="muted small">
          Private: never shown to followers or in your calendar feed. With research on, your nationalities, passport expiry
          month and upcoming places and dates go to the research model (Anthropic's Claude); names, notes, bookings and
          other people's plans never do.
        </p>
        <Fields form={form} names={["nationalities", "passport_expiry", "home_airports", "interests"]} />
        <Fields form={form} names={["travel_style", "agent_emails", "agent_research"]} />
        <div className="form-actions"><button type="submit" className="button">Save</button></div>
      </Form>

      {matters && (
        <div id="matters" className="decide">
          <Priorities priorities={matters.priorities} suggested={matters.suggested} weights={matters.weights}>
            <p className="muted small">
              What you look for in a place. Each <a href="/decide/">decision</a> starts from a copy of this list and rates its options against it.
              Private, like everything on this page. Something like step-free access may say something about your health: it stays here,
              and is never sent anywhere unless the <a href="/privacy/">privacy page</a> says so.
            </p>
          </Priorities>
        </div>
      )}

      <h2>Research agent</h2>
      <div className="card">
        {!agent_on ? (
          <p className="muted">
            Not set up on this server. The checks on your to-do list (Schengen days, passport validity) still run. You can
            also ask your own AI assistant through the connector to research a trip and save what it finds here.
          </p>
        ) : !has_agent ? (
          <p>
            The research agent looks up entry rules, documents and advisories for each upcoming trip, with sources, and
            writes place briefs. It's part of <a href="/pricing/">Plus</a>.
          </p>
        ) : (
          <>
            <p>
              {research_on ? "On: it researches weekly, and within the hour after you change a stay." : "Off. Turn it on above."}{" "}
              Used this month: ${spent} of ${budget}.
            </p>
            {blocked ? <p className="muted small">{blocked}</p>
              : <PostButton to="/todo/research/" className="button secondary">Research now</PostButton>}
            {runs.length > 0 && (
              <details className="past">
                <summary>Recent runs</summary>
                <ul className="plain small">
                  {runs.map((r) => (
                    <li key={r.id}>
                      <span>
                        {r.started}: {r.status}{r.ok && `, ${plural(r.findings, "finding")}, ${plural(r.briefs, "brief")}`} (${r.cost})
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
