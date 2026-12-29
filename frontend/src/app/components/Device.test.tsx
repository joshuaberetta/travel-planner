// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { keepSubscribed } from "@/lib/device";
import { Device, DevicePrompt } from "./Device";

const notify = vi.hoisted(() => vi.fn());
vi.mock("@/lib/router", () => ({ notify, useShared: () => ({ csrf: "token" }) }));

const KEY = "AQID", OLD = "BAUG"; // the bytes 1 2 3, and 4 5 6
const push = { key: KEY, devices: 0, kinds: [] };
let held: { endpoint: string; options: { applicationServerKey: ArrayBuffer }; unsubscribe: () => Promise<boolean>; toJSON: () => object } | null;
let known: string[], posts: { path: string; body: Record<string, unknown> }[], made: number;
let answer: { error?: string; on: boolean };

const address = (endpoint: string, key: number[]) => ({
  endpoint, options: { applicationServerKey: new Uint8Array(key).buffer },
  unsubscribe: async () => { held = null; return true; }, toJSON: () => ({ endpoint, keys: {} }),
});

beforeEach(() => {
  held = null; known = []; posts = []; made = 0; answer = { on: true };
  localStorage.clear(); notify.mockClear();
  const registration = { pushManager: {
    getSubscription: async () => held,
    subscribe: async ({ applicationServerKey }: { applicationServerKey: Uint8Array }) => {
      if (held) throw new Error("InvalidStateError");
      return (held = address(`new-${++made}`, [...applicationServerKey]));
    },
  } };
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { register: async () => registration, ready: Promise.resolve(registration), getRegistration: async () => registration } });
  vi.stubGlobal("PushManager", class {});
  vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn(async () => "granted") });
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  vi.stubGlobal("fetch", async (path: string, { body }: { body: string }) => {
    const sent = JSON.parse(body); posts.push({ path, body: sent });
    if (path === "/push/subscribe/") known = [...known.filter((e) => e !== sent.replaces), sent.endpoint];
    const said = path === "/push/device/" ? { on: known.includes(sent.endpoint) } : path === "/push/test/" ? answer : { ok: true };
    return { ok: !("error" in said), json: async () => said };
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("a tap turns this device on, and then it can be tried", async () => {
  render(<Device push={push} />);
  const button = await screen.findByRole("button", { name: "Turn on notifications on this device" });
  await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
  expect(Notification.requestPermission).not.toHaveBeenCalled(); // never by itself
  fireEvent.click(button);
  fireEvent.click(await screen.findByRole("button", { name: "Send a test notification" }));
  await waitFor(() => expect(notify).toHaveBeenCalledWith(expect.stringContaining("Sent."), "success"));
  expect(posts.at(-1)).toEqual({ path: "/push/test/", body: { endpoint: "new-1" } });
});

test("a refused test says so, and a dead address goes back to off", async () => {
  held = address("mine", [1, 2, 3]); known = ["mine"]; answer = { error: "Refused (code 403).", on: false };
  render(<Device push={push} />);
  fireEvent.click(await screen.findByRole("button", { name: "Send a test notification" }));
  await waitFor(() => expect(notify).toHaveBeenCalledWith("Refused (code 403)."));
  fireEvent.click(await screen.findByRole("button", { name: "Turn on notifications on this device" }));
  await waitFor(() => expect(known).toEqual(["new-1"])); // a new address, not the dead one again
});

test("somebody else's address on this browser doesn't count as on", async () => {
  held = address("theirs", [1, 2, 3]);
  render(<Device push={push} />);
  await screen.findByRole("button", { name: "Turn on notifications on this device" });
});

test("a device with an older key moves to the new one, if it was on", async () => {
  held = address("old", [4, 5, 6]);
  await keepSubscribed(KEY, "token");
  expect(held?.endpoint).toBe("old"); // not on for this person: left alone
  known = ["old"];
  await keepSubscribed(OLD, "token");
  expect(held?.endpoint).toBe("old"); // the same key
  await keepSubscribed(KEY, "token");
  expect(known).toEqual(["new-1"]);
  held = null;
  await keepSubscribed(KEY, "token");
  expect(made).toBe(1); // off stays off
});

test("the prompt shows once, in the Home Screen app only, and asks nothing itself", async () => {
  render(<DevicePrompt />);
  const link = await screen.findByRole("link", { name: "Turn them on" });
  expect(link.getAttribute("href")).toBe("/profile/#phone");
  fireEvent.click(screen.getByRole("button", { name: "Not now" }));
  cleanup();
  const again = render(<DevicePrompt />);
  await new Promise((r) => setTimeout(r, 20));
  expect(again.container.textContent).toBe("");
  cleanup(); localStorage.clear();
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const tab = render(<DevicePrompt />);
  await new Promise((r) => setTimeout(r, 20));
  expect(tab.container.textContent).toBe("");
  expect(Notification.requestPermission).not.toHaveBeenCalled();
});
