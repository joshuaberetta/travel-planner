import { T } from "../../i18n";

/** The box that vaccinations and insurance claims are stored on: shown with
 * the first entry of each, and never ticked for anyone. */
export default function HealthConsent({ consent }: { consent?: { privacy: string } | null }) {
  if (!consent) return null;
  return (
    <div className="field checks">
      <label className="check">
        <input type="checkbox" name="agree" required />{" "}
        <span>
          <T text="I agree that Vagemo stores these details, which can include health data, as the <a>privacy page</a> describes. I can withdraw this at any time by deleting them."
            a={<a href={consent.privacy} target="_blank" rel="noopener" />} />
        </span>
      </label>
    </div>
  );
}
