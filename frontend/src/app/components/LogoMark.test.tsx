// @vitest-environment jsdom
import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Logo } from "../../logo";
import { HeaderMark, LogoMark } from "./LogoMark";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });
const moving = (el: Element) => el.querySelectorAll(".logo.moving").length;

test("still when nothing is on its way, and it is the ordinary logo", () => {
  const { container } = render(<LogoMark working={false} />);
  expect(container.innerHTML).toBe(render(<Logo />).container.innerHTML);
});

test("it ends the round it is in, then stands still", () => {
  const { container, rerender } = render(<LogoMark working />);
  expect(moving(container)).toBe(1);
  rerender(<LogoMark working={false} />);
  expect(moving(container)).toBe(1);
  // jsdom knows no animations, so React listens for the event's older name there.
  for (const name of ["animationiteration", "webkitAnimationIteration"]) fireEvent(container.querySelector(".there")!, new Event(name, { bubbles: true }));
  expect(moving(container)).toBe(0);
});

test("it stops even where no round is ever shown", () => {
  const { container, rerender } = render(<LogoMark working />);
  rerender(<LogoMark working={false} />);
  act(() => { vi.advanceTimersByTime(2000); });
  expect(moving(container)).toBe(0);
});

test("only one moves: the header's stays still beside another", () => {
  const Both = ({ other }: { other: boolean }) => <><HeaderMark working />{other && <LogoMark working />}</>;
  const { container, rerender } = render(<Both other={false} />);
  expect(moving(container)).toBe(1);
  rerender(<Both other />);
  act(() => { vi.advanceTimersByTime(2000); });
  expect(moving(container)).toBe(1);
  expect(container.querySelector("svg")!.classList.contains("moving")).toBe(false);
  rerender(<Both other={false} />);
  expect(moving(container)).toBe(1);
});

test("moving, it is the same drawing, here and where the app opens", () => {
  const shapes = (html: string) => {
    const box = document.createElement("div");
    box.innerHTML = html;
    return ["rect", "path", "circle"].map((tag) => [...box.querySelectorAll(`.logo ${tag}`)].map((el) => ["x", "y", "width", "d", "cx", "cy", "r", "stroke-width", "fill"].map((a) => el.getAttribute(a)).join()));
  };
  const still = shapes(render(<Logo />).container.innerHTML);
  const live = shapes(render(<LogoMark working />).container.innerHTML);
  const opening = shapes(readFileSync("../templates/app.html", "utf8").match(/<svg[\s\S]*<\/svg>/)![0]);
  expect(live.map((s) => [...new Set(s)])).toEqual(still);
  expect(opening).toEqual(live);
});
