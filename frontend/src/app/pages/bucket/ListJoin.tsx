/* A shared list's invite link, opened: its name, whose it is, and a way onto it. */
import { Icon } from "@/components/Icon";
import { Form } from "@/lib/router";
import "../../../styles/bucket.css";
import "../../../styles/group.css";
import { t } from "../../../i18n";

export default function ListJoin({ invitation: i }: { invitation: { name: string; by: string } | null }) {
  if (!i) {
    return (
      <div className="narrow">
        <h1>{t("This link isn't open")}</h1>
        <p className="empty">{t("It may have been turned off. Ask whoever sent it for a new one.")}</p>
      </div>
    );
  }
  return (
    <div className="narrow group-trip">
      <div className="card g-invite">
        <span className="g-invite-mark"><Icon name="star" /></span>
        <p className="muted small">{t("{by} asks you onto a shared list of adventures", { by: i.by })}</p>
        <h1>{i.name}</h1>
        <p className="small muted">{t("Everyone on the list sees its ideas, votes and comments, and your name on what you add. They see nothing else of yours: not your plans, and not your own adventures unless you put one on the list.")}</p>
        <Form className="bl-inline">
          <button type="submit" name="answer" value="accept" className="button">{t("Join the list")}</button>
          <button type="submit" name="answer" value="decline" className="link muted">{t("No thanks")}</button>
        </Form>
      </div>
    </div>
  );
}
