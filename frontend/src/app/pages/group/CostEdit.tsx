/* Change one shared cost, and add or remove its receipts. */
import { CostForm, type CostFormData } from "@/components/CostForm";
import { Back } from "@/components/bits";
import { Receipt, receiptAlt } from "@/components/Receipt";
import { PostButton } from "@/lib/router";
import type { CostRow } from "./Costs";
import "../../../styles/group.css";
import { t } from "../../../i18n";

interface Props {
  trip: { code: string; title: string };
  cost: CostRow;
  form: CostFormData;
  errors: string[];
  urls: { self: string; back: string };
}

export default function CostEdit({ cost, form, errors, urls }: Props) {
  return (
    <div className="narrow group-trip costs">
      <Back href={urls.back}>{cost.description}</Back>
      <h1>{t("Change a cost")}</h1>
      <div className="card"><CostForm form={form} action={urls.self} errors={errors} submit={t("Save")} receiptsLeft={form.max_receipts - cost.receipts.length} /></div>
      {cost.receipts.length > 0 && (
        <section className="g-section">
          <h2>{t("Receipts")}</h2>
          <ul className="cost-receipt-list">
            {cost.receipts.map((r, i) => (
              <li key={r.id}>
                <Receipt file={r} alt={receiptAlt(i + 1, cost.description)} look="side" />
                <PostButton className="button secondary small" to={urls.self} data={{ do: "receipt_delete", id: r.id }} danger confirm={t("Remove this receipt?")}>{t("Remove")}</PostButton>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
