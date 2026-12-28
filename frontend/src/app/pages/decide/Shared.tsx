/* Someone else's decision, for a person asked to compare it. They can say
   which option they would go for and put one forward; nothing else. */
import { Back } from "@/components/bits";
import { SharedHead, SharedOptions, type SharedView } from "@/components/SharedDecision";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

export const wide = true;

interface Props { shared: SharedView; urls: { do: string; back: string } }

export default function Shared({ shared, urls }: Props) {
  const open = shared.status === "open";
  const mine = shared.your_preference;
  return (
    <div className="decide compare">
      <Back href={urls.back}>{t("Decide")}</Back>
      <SharedHead view={shared} />
      <p className="lede">{t("You see the options and their routes. Only {name} can change or choose them; choosing changes nothing in your own plans.", { name: shared.by })}</p>

      <SharedOptions view={shared} under={(o) => open && (
        mine?.option_id === o.id ? (
          <div className="shared-pick">
            <p><strong>{t("You'd go for this one")}</strong>{mine.comment && <> · <span className="muted">{mine.comment}</span></>}</p>
            <PostButton className="button secondary small" to={urls.do} data={{ do: "unprefer" }}>{t("Take it back")}</PostButton>
          </div>
        ) : (
          <Form action={urls.do} className="shared-pick">
            <input type="hidden" name="do" value="prefer" />
            <input type="hidden" name="option" value={o.id} />
            <label className="sr-only" htmlFor={`why-${o.id}`}>{t("Why, in a few words (optional)")}</label>
            <input id={`why-${o.id}`} name="comment" maxLength={200} placeholder={t("Why, in a few words (optional)")} />
            <button type="submit" className="button small">{t("I'd go for this one")}</button>
          </Form>
        )
      )} />

      {open && (
        <section className="card" aria-labelledby="suggest">
          <h2 id="suggest">{t("Suggest another option")}</h2>
          <p className="muted small">{t("{name} sees it and decides whether to add it.", { name: shared.by })}</p>
          <Form action={urls.do} className="shared-suggest" clear>
            <input type="hidden" name="do" value="suggest" />
            <p><label htmlFor="s-title">{t("What you'd suggest")}</label><input id="s-title" name="title" required maxLength={200} /></p>
            <p><label htmlFor="s-note">{t("Why (optional)")}</label><input id="s-note" name="note" maxLength={300} /></p>
            <button type="submit" className="button secondary">{t("Suggest it")}</button>
          </Form>
        </section>
      )}
      {shared.your_suggestions.length > 0 && (
        <section className="card" aria-labelledby="suggested">
          <h2 id="suggested">{t("What you suggested")}</h2>
          <ul className="together-list">
            {shared.your_suggestions.map((s) => (
              <li key={s.id}>
                <strong>{s.title}</strong> <span className="tag">{s.status_label}</span>{s.note && <> <span className="muted">{s.note}</span></>}
                {s.status === "open" && <> <PostButton className="link" to={urls.do} data={{ do: "withdraw", id: s.id }}>{t("Take it back")}</PostButton></>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="muted small">
        {t("You don't see their budget, costs, notes or other plans, and they don't see yours.")}{" "}
        <PostButton className="link" to={urls.do} data={{ do: "leave" }} danger confirm={t("Stop seeing this? What you said here is removed.")}>{t("Leave this")}</PostButton>
      </p>
    </div>
  );
}
