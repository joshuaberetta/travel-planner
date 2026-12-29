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

/** Opened from the Home Screen, not in a browser tab. */
export const installed = () =>
  matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;

/** On an iPhone or iPad, notifications only work once the site is on the Home
    Screen. An iPad says it is a Mac, but no Mac has a touch screen. */
export const needsHomeScreen = () =>
  (/iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1)) && !installed();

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

async function current(): Promise<PushSubscription | null> {
  if (!canPush()) return null;
  const registration = await navigator.serviceWorker.getRegistration("/");
  return (await registration?.pushManager.getSubscription()) ?? null;
}

/** Is this device on for the person signed in? The server knows: the browser
    can hold an address that has died, or that someone else turned on. */
export async function isOn(csrf: string): Promise<boolean> {
  const subscription = await current();
  return !!subscription && !!(await send("/push/device/", csrf, { endpoint: subscription.endpoint })).on;
}

/** The worker, once it runs. `ready` alone waits for ever when none was registered. */
async function worker(): Promise<ServiceWorkerRegistration> {
  await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  return Promise.race([
    navigator.serviceWorker.ready,
    new Promise<never>((_, fail) => { setTimeout(() => fail(new Error("no worker")), 10000); }),
  ]);
}

/* A new address for this device. Any it had goes first: a browser refuses a
   second key, and hands a dead address out again. */
async function subscribe(key: string, csrf: string) {
  const registration = await worker();
  const before = await registration.pushManager.getSubscription();
  await before?.unsubscribe();
  const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  await send("/push/subscribe/", csrf, { ...subscription.toJSON(), replaces: before?.endpoint });
}

/** Ask permission, subscribe this device and tell the server. Returns
    "on", or "denied" when the person or the browser said no. Call it straight
    from a tap: an iPhone asks at no other time. */
export async function turnOn(key: string, csrf: string): Promise<"on" | "denied"> {
  if ((await Notification.requestPermission()) !== "granted") return "denied";
  await subscribe(key, csrf);
  return "on";
}

/** When the app opens: a device this person turned on, with a key the site no
    longer uses, gets a new address. Never turns on one that was off. */
export async function keepSubscribed(key: string, csrf: string) {
  const subscription = await current();
  const used = subscription?.options.applicationServerKey;
  if (!key || !subscription || !used || Notification.permission !== "granted") return;
  const now = bytes(key), old = new Uint8Array(used);
  if (old.length === now.length && old.every((b, i) => b === now[i])) return;
  if (await isOn(csrf)) await subscribe(key, csrf);
}

export async function turnOff(csrf: string) {
  const subscription = await current();
  if (!subscription) return;
  await send("/push/unsubscribe/", csrf, { endpoint: subscription.endpoint });
  await subscription.unsubscribe();
}

/** Send this device a test. Says what went wrong, in the server's words, and
    whether the device is still on. */
export async function test(csrf: string): Promise<{ error?: string; on: boolean }> {
  const endpoint = (await current())?.endpoint;
  const response = await fetch("/push/test/", {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify({ endpoint }),
  });
  return response.json();
}

export const saveKinds = (csrf: string, on: string[]) => send("/push/kinds/", csrf, { on });
