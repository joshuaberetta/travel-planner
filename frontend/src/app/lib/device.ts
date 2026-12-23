/* The Home Screen app's plumbing: the service worker that keeps an offline
   copy of what's next, and this device's notifications. */

const supported = () => "serviceWorker" in navigator;

/** Register the worker for signed-in people and refresh its offline copy.
    Signed out, tell any worker left from before to forget what it kept. */
export function keepOffline(signedIn: boolean) {
  if (!supported() || location.protocol !== "https:" && location.hostname !== "localhost") return;
  if (!signedIn) {
    void navigator.serviceWorker.getRegistration("/").then((r) => r?.active?.postMessage("forget"));
    return;
  }
  void navigator.serviceWorker.register("/sw.js", { scope: "/" }).then(async () => {
    const ready = await navigator.serviceWorker.ready;
    ready.active?.postMessage("refresh");
  }).catch(() => { /* private mode or blocked: the site works without it */ });
}

export const canPush = () => supported() && "PushManager" in window && "Notification" in window;

/** On an iPhone, notifications only work once the site is on the Home Screen. */
export const needsHomeScreen = () =>
  /iPhone|iPad|iPod/.test(navigator.userAgent) && !matchMedia("(display-mode: standalone)").matches;

function bytes(base64url: string) {
  const text = atob(base64url.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(base64url.length / 4) * 4, "="));
  return Uint8Array.from(text, (c) => c.charCodeAt(0));
}

async function send(path: string, csrf: string, body: unknown) {
  const response = await fetch(path, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "failed");
  return data;
}

export async function current(): Promise<PushSubscription | null> {
  if (!canPush()) return null;
  const registration = await navigator.serviceWorker.getRegistration("/");
  return (await registration?.pushManager.getSubscription()) ?? null;
}

/** Ask permission, subscribe this device and tell the server. Returns
    "on", or "denied" when the person or the browser said no. */
export async function turnOn(key: string, csrf: string): Promise<"on" | "denied"> {
  if ((await Notification.requestPermission()) !== "granted") return "denied";
  const registration = await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  await send("/push/subscribe/", csrf, subscription.toJSON());
  return "on";
}

export async function turnOff(csrf: string) {
  const subscription = await current();
  if (!subscription) return;
  await send("/push/unsubscribe/", csrf, { endpoint: subscription.endpoint });
  await subscription.unsubscribe();
}

export const saveKinds = (csrf: string, on: string[]) => send("/push/kinds/", csrf, { on });
