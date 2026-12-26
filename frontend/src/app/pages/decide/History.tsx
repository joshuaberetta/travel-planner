import { Pager, type PagerData } from "@/components/Pager";
import { Back } from "@/components/bits";
import type { DecisionHead, Version } from "@/components/DecideTypes";
import { t } from "../../../i18n";

export default function History({ decision, history, latest, pager }: { decision: DecisionHead; history: Version[]; latest: number; pager?: PagerData | null }) {
  return (
    <div className="decide">
      <Back href={decision.url}>{decision.title}</Back>
      <h1>{t("History")}</h1>
      <p className="lede">{t("Every change to this decision, newest first. Changes made within a couple of minutes of each other are kept as one.")}</p>
      <ol className="card history full">
        {history.map((v) => (
          <li key={v.number}>
            <span className="history-what">{v.summary}</span>
            <span className="muted small">{v.when}{v.by !== "you" && ` · ${t("by {by}", { by: v.by })}`}</span>
            {v.number === latest ? <span className="tag">{t("Now")}</span> : <a href={v.url}>{t("See this version")}</a>}
          </li>
        ))}
      </ol>
      <Pager pager={pager} label={t("Older changes")} />
    </div>
  );
}
