/* The server's key isn't the one the figures were sealed with. */
import { t } from "../i18n";

export default function Locked() {
  return (
    <div className="narrow">
      <h1>{t("Net worth")}</h1>
      <div className="card error box" role="alert">
        <p><strong>{t("Your figures can't be opened.")}</strong></p>
        <p>{t("They were sealed with another key than the one the server has now. Nothing is lost and nothing can be saved until PRIVATE_MONEY_KEY on the server is the first one again.")}</p>
      </div>
    </div>
  );
}
