import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";
import { ACCEPT, type Choice, type PolicyProps, size } from "./types";

interface Props { policy: PolicyProps | null; templates: Choice[]; back: string; self: string }

/** The one policy you claim on, and each period it ran for. */
export default function Policy({ policy, templates, back, self }: Props) {
  return (
    <div className="narrow claim-pages">
      <Back href={back}>{t("Insurance claims")}</Back>
      <h1>{t("Your policy")}</h1>
      <Form className="card form">
        <input type="hidden" name="do" value="save" />
        <p><label htmlFor="policy-template">{t("Insurer's checklist")}</label>
          <select id="policy-template" name="template" defaultValue={policy?.template ?? templates[0]?.value}>
            {templates.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select></p>
        <p><label htmlFor="policy-insurer">{t("Insurer")}</label>
          <input id="policy-insurer" name="insurer" maxLength={120} defaultValue={policy?.insurer ?? ""} autoComplete="off" /></p>
        <p><label htmlFor="policy-plan">{t("Plan")}</label>
          <input id="policy-plan" name="plan" maxLength={120} defaultValue={policy?.plan ?? ""} autoComplete="off" /></p>
        <p><label htmlFor="policy-number">{t("Policy number")}</label>
          <input id="policy-number" name="number" maxLength={80} defaultValue={policy?.number ?? ""} autoComplete="off" /></p>
        <p><label htmlFor="policy-contact">{t("Claims email or link")}</label>
          <input id="policy-contact" name="contact" maxLength={200} defaultValue={policy?.contact ?? ""} autoComplete="off" /></p>
        <p><label htmlFor="policy-renews">{t("Renews every (days)")}</label>
          <input id="policy-renews" name="renews_days" type="number" min={1} max={366} defaultValue={policy?.renews_days ?? ""} aria-describedby="policy-renews-help" />
          <span id="policy-renews-help" className="help">{t("Leave empty if it doesn't renew.")}</span></p>
        <p><label htmlFor="policy-notes">{t("Notes")}</label>
          <textarea id="policy-notes" name="notes" rows={3} defaultValue={policy?.notes ?? ""} /></p>
        <div className="form-actions"><button type="submit" className="button">{t("Save")}</button></div>
      </Form>
      {policy && (
        <>
          <section className="card form" aria-labelledby="periods">
            <h2 id="periods">{t("Periods")}</h2>
            <p className="muted small">{t("Each stretch the policy ran for. A visit is matched to the period it fell in, and the last day to claim is counted from that period's end.")}</p>
            {policy.periods.length > 0 && (
              <ul className="claim-periods">
                {policy.periods.map((p) => (
                  <li key={p.id}>
                    <span>{p.start} – {p.end}{p.now && <span className="pill">{t("now")}</span>}</span>
                    <PostButton to={self} className="link small" data={{ do: "period_remove", id: String(p.id) }} danger confirm={t("Remove this period?")}>{t("Remove")}</PostButton>
                  </li>
                ))}
              </ul>
            )}
            <Form key={`period-${policy.periods.length}`}>
              <input type="hidden" name="do" value="period" />
              <div className="claim-row">
                <p><label htmlFor="period-start">{t("Starts")}</label><input id="period-start" name="start" type="date" required /></p>
                <p><label htmlFor="period-end">{t("Ends")}</label><input id="period-end" name="end" type="date" /></p>
                <p><label htmlFor="period-count">{t("How many in a row")}</label><input id="period-count" name="count" type="number" min={1} max={60} defaultValue={1} /></p>
              </div>
              <p className="help">{t("With no end, each period lasts the renewal length above.")}</p>
              <div className="form-actions"><button type="submit" className="button secondary">{t("Add")}</button></div>
            </Form>
          </section>
          <section className="card form" aria-labelledby="wording">
            <h2 id="wording">{t("Policy wording")}</h2>
            {policy.wording
              ? <p><a href={policy.wording.url} target="_blank" rel="noreferrer">{policy.wording.name}</a> <span className="muted small">{size(policy.wording.size)}</span></p>
              : <p className="muted small">{t("Keep a copy of the wording you bought, so you can check what it says later.")}</p>}
            <Form encType="multipart/form-data" native>
              <input type="hidden" name="do" value="wording" />
              <input type="file" name="file" accept={ACCEPT} required aria-label={t("Policy wording file")} />
              <div className="form-actions"><button type="submit" className="button secondary">{policy.wording ? t("Replace") : t("Attach")}</button></div>
            </Form>
          </section>
          <section className="card">
            <h2>{policy.template_name}</h2>
            <p className="muted small">{t("Checklist version {version}. Source: {source}. Last checked {date}.", { version: policy.version, source: policy.source.replace(/[.。]\s*$/, ""), date: policy.checked })}</p>
            {policy.template_notes.length > 0 && <ul className="small">{policy.template_notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          </section>
          <p><PostButton to={self} className="link danger" data={{ do: "delete" }} confirm={t("Delete your policy and its periods? Your claims stay.")}>{t("Delete this policy")}</PostButton></p>
        </>
      )}
    </div>
  );
}
