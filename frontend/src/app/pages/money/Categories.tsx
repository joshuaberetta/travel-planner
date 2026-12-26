import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

interface Props { fixed: string[]; own: { name: string; used: boolean; kept: boolean }[]; back: string }

/** The categories you made up for your spending, beside the fixed ones. */
export default function Categories({ fixed, own, back }: Props) {
  return (
    <div className="narrow">
      <Back href={back}>{t("Money")}</Back>
      <h1>{t("Your categories")}</h1>
      <p className="lede">{t("Categories of your own, such as coffee. Each gets its own line in your totals, and only you have this list.")}</p>
      <Form className="card form">
        <input type="hidden" name="do" value="add" />
        <p><label htmlFor="category-name">{t("A new category")}</label>
          <input id="category-name" name="name" maxLength={40} required autoComplete="off" /></p>
        <div className="form-actions"><button type="submit" className="button">{t("Add")}</button></div>
      </Form>
      {own.length > 0 ? (
        <ul className="card own-cats">
          {own.map((c) => (
            <li key={c.name} className="form-actions wrap">
              <strong>{c.name}</strong>
              {c.used && <span className="muted small">{t("in use")}</span>}
              {c.kept && !c.used && <PostButton to="/money/categories/" data={{ do: "remove", name: c.name }} className="link small">{t("Take off")}</PostButton>}
            </li>
          ))}
        </ul>
      ) : <p className="empty">{t("None yet. Add one here, or type one on an expense.")}</p>}
      <p className="muted small">{t("Always there: {list}.", { list: fixed.join(", ") })}</p>
    </div>
  );
}
