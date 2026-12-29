/* "On your phone": adding the site to the Home Screen, and notifications on
   this device with a switch per kind. */
import { useEffect, useState } from "react";
import { canPush, installed, isOn, needsHomeScreen, saveKinds, test, turnOff, turnOn } from "@/lib/device";
import { notify, useShared } from "@/lib/router";
import { t } from "../../i18n";

export interface PushState { key: string; devices: number; kinds: { id: string; label: string; on: boolean }[] }

export function Device({ push }: { push: PushState | null }) {
  const { csrf } = useShared();
  const [here, setHere] = useState<"unknown" | "on" | "off">("unknown");
  const [busy, setBusy] = useState(false);
  const [kinds, setKinds] = useState(push?.kinds ?? []);
  useEffect(() => { void isOn(csrf).then((on) => setHere(on ? "on" : "off")).catch(() => setHere("off")); }, [csrf]);

  const act = async (work: () => Promise<unknown>, after: "on" | "off") => {
    setBusy(true);
    try {
      const result = await work();
      if (result === "denied") notify(t("Notifications are blocked for this site. Allow them in your browser or phone settings, then try again."));
      else setHere(after);
    } catch { notify(t("That didn't work. Try again in a moment.")); }
    setBusy(false);
  };
  const tryIt = async () => {
    setBusy(true);
    try {
      const { error, on } = await test(csrf);
      if (error) notify(error);
      else notify(t("Sent. It should show on this device in a moment."), "success");
      if (!on) setHere("off");
    } catch { notify(t("That didn't work. Try again in a moment.")); }
    setBusy(false);
  };
  const toggle = (id: string) => {
    const next = kinds.map((k) => (k.id === id ? { ...k, on: !k.on } : k));
    setKinds(next);
    void saveKinds(csrf, next.filter((k) => k.on).map((k) => k.id)).catch(() => { setKinds(kinds); notify(t("That didn't work. Try again in a moment.")); });
  };

  return (
    <div className="card">
      <p>{t("Add Vagemo to your Home Screen to open it like an app. Your next stays and bookings are kept on the phone, so you can read them with no connection.")}</p>
      <p className="muted small">{t("iPhone: in Safari, tap Share, then “Add to Home Screen”. Android: in Chrome, open the menu, then “Add to Home screen” or “Install app”.")}</p>
      {push && (
        <>
          <h3>{t("Notifications")}</h3>
          {!canPush() || needsHomeScreen() ? (
            <p className="muted">{needsHomeScreen() ? t("On an iPhone, add Vagemo to your Home Screen first, then open it from there to turn notifications on.") : t("This browser can't show notifications.")}</p>
          ) : here === "on" ? (
            <>
              <p><strong>{t("On for this device.")}</strong>{" "}<button type="button" className="link" disabled={busy} onClick={() => act(() => turnOff(csrf), "off")}>{t("Turn off here")}</button></p>
              <p><button type="button" className="button secondary" disabled={busy} onClick={() => void tryIt()}>{t("Send a test notification")}</button></p>
            </>
          ) : (
            <p><button type="button" className="button secondary" disabled={busy || here === "unknown"} onClick={() => act(() => turnOn(push.key, csrf), "on")}>{t("Turn on notifications on this device")}</button></p>
          )}
          <fieldset className="device-kinds">
            <legend className="muted small">{t("What to notify you about, on every device:")}</legend>
            {kinds.map((k) => (
              <label key={k.id}><input type="checkbox" checked={k.on} onChange={() => toggle(k.id)} /> {k.label}</label>
            ))}
          </fieldset>
          <p className="muted small">{t("A notification says the same as the subject of the email it comes with, and no more.")}</p>
        </>
      )}
    </div>
  );
}

const ASKED = "push-asked";
const asked = () => { try { return !!localStorage.getItem(ASKED); } catch { return true; } };

/** In the Home Screen app, while notifications are off here: where to turn
    them on. Shown until it is followed or put away, then never again. */
export function DevicePrompt() {
  const { csrf } = useShared();
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!installed() || !canPush() || Notification.permission === "denied" || asked()) return;
    void isOn(csrf).then((on) => setShow(!on)).catch(() => { /* no connection: another time */ });
  }, [csrf]);
  const done = () => { try { localStorage.setItem(ASKED, "1"); } catch { /* private mode */ } setShow(false); };
  if (!show) return null;
  return (
    <section className="card device-prompt" aria-label={t("Notifications")}>
      <p>{t("Notifications are off on this device. Turn them on to hear about follow requests, overlaps and trips here too.")}</p>
      <p className="actions"><a className="button small" href="/profile/#phone" onClick={done}>{t("Turn them on")}</a> <button type="button" className="link" onClick={done}>{t("Not now")}</button></p>
    </section>
  );
}
