/* Shared lists of adventures: the ones you keep or are on, invitations to
   answer, and a form to start one. */
import { Icon } from "@/components/Icon";
import { Back, Empty, PageHead } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Row { code: string; name: string; note: string; own: boolean; owner: { name: string }; people: number; ideas: number; url: string }
interface Props {
  lists: Row[];
  invitations: { id: number; name: string; by: string }[];
  urls: { adventures: string; people: string };
}

export default function Lists({ lists, invitations, urls }: Props) {
  return (
    <div className="narrow bucket">
      <Back href={urls.adventures}>{t("Adventures")}</Back>
      <PageHead title={t("Shared lists")} />
      <p className="lede">{t("A list a few of you keep together: weekend ideas with friends, trips with family. Everyone on it adds ideas, votes and comments, and any idea can become a group trip. Only the people on a list see it.")}</p>

      {invitations.length > 0 && (
        <section>
          <h2>{t("Invitations")}</h2>
          <ul className="bl-taglist">
            {invitations.map((i) => (
              <li key={i.id} className="card">
                <p className="bl-tagname"><strong>{i.name}</strong> <span className="muted small">{t("{by} asks you onto it", { by: i.by })}</span></p>
                <div className="bl-addtag">
                  <PostButton to="" data={{ do: "accept", list: i.id }} className="button small">{t("Join the list")}</PostButton>
                  <PostButton to="" data={{ do: "decline", list: i.id }} className="link muted">{t("No thanks")}</PostButton>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {lists.length === 0
        ? <Empty>{t("No shared lists yet. Start one below and ask people onto it.")}</Empty>
        : (
          <ul className="bl-taglist">
            {lists.map((l) => (
              <li key={l.code} className="card">
                <p className="bl-tagname"><a href={l.url}><strong>{l.name}</strong></a> {!l.own && <span className="muted small">{t("kept by {name}", { name: l.owner.name })}</span>}</p>
                {l.note && <p className="muted">{l.note}</p>}
                <p className="muted small">{tn("{n} person", "{n} people", l.people)} · {tn("{n} idea", "{n} ideas", l.ideas)}</p>
              </li>
            ))}
          </ul>
        )}

      <section className="card sl-new">
        <h2>{t("Start a list")}</h2>
        <Form className="sl-form">
          <input type="hidden" name="do" value="create" />
          <label>{t("Name")}<input name="name" maxLength={80} required placeholder={t("Weekends with the climbing lot")} /></label>
          <label>{t("What it's for (optional)")}<input name="note" maxLength={300} /></label>
          <button type="submit" className="button"><Icon name="plus" />{t("Start the list")}</button>
        </Form>
      </section>
    </div>
  );
}
