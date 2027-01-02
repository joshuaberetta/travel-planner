// @vitest-environment jsdom
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { dotsOf, Globe, nextHop, ROUTE, SPOTS, type Hop } from "./Globe";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const red = (el: Element) => { const c = [...el.querySelectorAll(".there")].at(-1)!; return [Number(c.getAttribute("cx")), Number(c.getAttribute("cy"))].join(); };
const wait = (ms: number) => act(() => { vi.advanceTimersByTime(ms); });

test("each trip leaves from where the last one landed, never straight back, inside the globe", () => {
  let hop: Hop = ROUTE;
  const order: number[] = [];
  for (let i = 0; i < 300; i++) {
    const next = nextHop(hop);
    expect(next.from).toBe(hop.to);
    expect([hop.from, hop.to]).not.toContain(next.to);
    for (const d of dotsOf(next)) expect(Math.hypot(d.x - 32, d.y - 32)).toBeLessThan(28);
    order.push(next.to);
    hop = next;
  }
  expect(new Set(order).size).toBe(SPOTS.length);
});

test("it starts as the logo, and is slow in the menu and quicker while Vee thinks", () => {
  const idle = render(<Globe />).container;
  expect(red(idle)).toBe("47,21");
  wait(1700);
  expect(red(idle)).toBe("47,21");
  wait(2600);
  expect(red(idle)).not.toBe("47,21");
  cleanup();
  const busy = render(<Globe thinking />).container;
  wait(400);
  expect(red(busy)).not.toBe("47,21");
});

test("the menu's stands still beside one that thinks", () => {
  const Both = ({ thinking }: { thinking: boolean }) => <><p><Globe /></p>{thinking && <Globe thinking />}</>;
  const { container, rerender } = render(<Both thinking />);
  wait(20000);
  expect(red(container.querySelector("p")!)).toBe("47,21");
  rerender(<Both thinking={false} />);
  wait(4300);
  expect(red(container.querySelector("p")!)).not.toBe("47,21");
});

test("it stands still where less movement is asked for, and in a hidden tab", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  const calm = render(<Globe thinking />).container;
  wait(20000);
  expect(red(calm)).toBe("47,21");
  cleanup();
  vi.unstubAllGlobals();
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  const away = render(<Globe thinking />).container;
  wait(20000);
  expect(red(away)).toBe("47,21");
  hidden.mockReturnValue(false);
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  wait(400);
  expect(red(away)).not.toBe("47,21");
});
