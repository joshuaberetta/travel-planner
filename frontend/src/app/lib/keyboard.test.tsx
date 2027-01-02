// @vitest-environment jsdom
import { act, cleanup, render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useKeyboard } from "./keyboard";

/* An iPhone, as it behaves with a page behind its keyboard: what is seen gets
   smaller, the page is moved to show the box, window.innerHeight follows now
   and then, and scrolling the document moves what is seen once more. */
const FULL = 793, KEYBOARD = 395;
let view: EventTarget & { height: number; offsetTop: number; scale: number };
let scrolls: number;
const root = document.documentElement;
const fire = (kind: "resize" | "scroll", change: Partial<{ height: number; offsetTop: number }> = {}) => act(() => {
  Object.assign(view, change);
  view.dispatchEvent(new Event(kind));
  vi.advanceTimersByTime(17);
});
const inner = (height: number) => vi.stubGlobal("innerHeight", height);

function Box({ on }: { on: boolean }) {
  const box = useRef<HTMLTextAreaElement>(null);
  useKeyboard(box, on);
  return <div className="chat-foot"><textarea ref={box} /></div>;
}

beforeEach(() => {
  vi.useFakeTimers();
  scrolls = 0;
  view = Object.assign(new EventTarget(), { height: FULL, offsetTop: 0, scale: 1 });
  vi.stubGlobal("visualViewport", view);
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  inner(FULL);
  vi.stubGlobal("scrollTo", () => {
    scrolls++;
    view.offsetTop = view.offsetTop ? 0 : KEYBOARD;
    setTimeout(() => view.dispatchEvent(new Event("scroll")), 16);
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

test("the keyboard comes once: the page follows what is seen, and nothing answers itself", () => {
  const { rerender, container } = render(<Box on={false} />);
  container.querySelector("textarea")!.focus();
  rerender(<Box on />);
  const puts = vi.spyOn(root.style, "setProperty");
  fire("resize", { height: FULL - KEYBOARD });
  fire("scroll", { offsetTop: KEYBOARD });
  puts.mockClear();
  // innerHeight goes to and fro, and the same events come again.
  for (let i = 0; i < 20; i++) { inner(i % 2 ? FULL : FULL - KEYBOARD); fire(i % 3 ? "scroll" : "resize"); }
  act(() => { vi.advanceTimersByTime(3000); });
  expect(puts).not.toHaveBeenCalled();
  expect(scrolls).toBe(0);
  expect([root.style.getPropertyValue("--seen-top"), root.style.getPropertyValue("--seen-height")]).toEqual(["395px", "398px"]);
  expect(document.activeElement).toBe(container.querySelector("textarea"));
});

test("when it goes, the page has the whole screen again, whatever the phone still says", () => {
  const { rerender } = render(<Box on />);
  fire("resize", { height: FULL - KEYBOARD, offsetTop: KEYBOARD });
  fire("resize", { height: FULL, offsetTop: 24 });
  rerender(<Box on={false} />);
  expect(root.style.getPropertyValue("--seen-top") + root.style.getPropertyValue("--seen-height")).toBe("");
});

test("folding the keyboard away leaves the box", () => {
  const { rerender, container } = render(<Box on={false} />);
  const box = container.querySelector("textarea")!;
  box.focus();
  rerender(<Box on />);
  fire("resize", { height: FULL - KEYBOARD });
  act(() => { vi.advanceTimersByTime(400); });
  expect(document.activeElement).toBe(box);
  fire("resize", { height: FULL });
  act(() => { vi.advanceTimersByTime(400); });
  expect(document.activeElement).not.toBe(box);
});
