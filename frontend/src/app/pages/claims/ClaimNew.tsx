import { Back } from "@/components/bits";
import { Form } from "@/lib/router";
import { t } from "../../../i18n";

interface Props { back: string; exclusions: string; has_policy: boolean }

/** Start a claim: one illness or injury, however many visits it takes. */
export default function ClaimNew({ back, exclusions, has_policy }: Props) {
  return (
    <div className="narrow claim-pages">
      <Back href={back}>{t("Insurance claims")}</Back>
      <h1>{t("New claim")}</h1>
      <p className="lede">{t("One claim is one illness or injury. It can hold several visits: a clinic, a hospital and the pharmacies.")}</p>
      <p className="card claim-ask">{exclusions}</p>
      {!has_policy && <p className="muted small">{t("You haven't added your policy yet. You can do that afterwards.")}</p>}
      <Form className="card form">
        <p><label htmlFor="claim-title">{t("Title")}</label>
          <input id="claim-title" name="title" maxLength={120} required autoComplete="off" aria-describedby="claim-title-help" />
          <span id="claim-title-help" className="help">{t("Your own words, to tell claims apart. Vagemo never asks for the diagnosis.")}</span></p>
        <p><label htmlFor="claim-country">{t("Country (two letters)")}</label>
          <input id="claim-country" name="country" maxLength={2} size={4} autoComplete="off" /></p>
        <p><label><input type="checkbox" name="accident" /> {t("It was an accident")}</label></p>
        <p><label><input type="checkbox" name="hospital_stay" /> {t("It includes a hospital stay")}</label></p>
        <div className="form-actions"><button type="submit" className="button">{t("Start the claim")}</button></div>
      </Form>
    </div>
  );
}
