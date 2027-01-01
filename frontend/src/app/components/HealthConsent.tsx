import { useEffect, useRef, useState } from "react";
import { T, t } from "../../i18n";

/** The box that vaccinations and insurance claims are stored on: shown with
 * the first entry of each, and never ticked for anyone. Saving without it is
 * stopped here, with our own words beside the box in the person's language,
 * and what they typed stays; the server refuses it too. */
export default function HealthConsent({ consent }: { consent?: { privacy: string } | null }) {
  const box = useRef<HTMLInputElement>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    const form = box.current?.form;
    if (!form) return;
    // Before the form's own handler, so that nothing is sent.
    const check = (ev: Event) => {
      if (box.current?.checked) return;
      ev.preventDefault();
      ev.stopImmediatePropagation();
      setMissing(true);
      box.current?.focus();
    };
    form.addEventListener("submit", check, true);
    return () => form.removeEventListener("submit", check, true);
  }, [consent]);
  if (!consent) return null;
  return (
    <div className="field checks">
      <label className="check">
        <input ref={box} type="checkbox" name="agree" aria-invalid={missing || undefined} aria-describedby={missing ? "agree-missing" : undefined}
          onChange={(ev) => { if (ev.target.checked) setMissing(false); }} />{" "}
        <span>
          <T text="I agree that Vagemo stores these details, which can include health data, as the <a>privacy page</a> describes. I can withdraw this at any time by deleting them."
            a={<a href={consent.privacy} target="_blank" rel="noopener" />} />
        </span>
      </label>
      {missing && <small id="agree-missing" className="error" role="alert">{t("Tick the box to agree before you save. Nothing was stored.")}</small>}
    </div>
  );
}
