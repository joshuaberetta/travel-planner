import { cleanup, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import Ideas from "./Ideas";

vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));
afterEach(cleanup);

const place = (id: number, checked: boolean) => ({
  id, name: `Place ${id}`, country_name: "Somewhere", pitch: "", climate: "", tags: [], cost_label: "", year: [], months: [], reasons: [], highlight: "", rating: "best", been: false, taken: false,
  sources: checked ? [{ title: "A source", url: "https://example.org/" }] : [], checked: checked ? "1 Dec 2026" : null,
});
const show = (...checked: boolean[]) => render(
  <Ideas start="" end="" months={["May"]} places={checked.map((c, i) => place(i + 1, c)) as never} total={checked.length} wishes={{ tags: [], cheap: false, quiet: false }}
    new_only={false} from_you={false} tags={[]} gaps={[]} decision={null} max_picks={3} urls={{ self: "", details: "" }} />).container;
const NOTE = "Starter notes, not yet checked against sources";
const said = (page: HTMLElement) => page.textContent!.split(NOTE).length - 1;

test("starter notes are said once above the cards", () => {
  const page = show(false, false, false);
  expect(said(page)).toBe(1);
  expect(page.querySelector(".idea-list")!.textContent).not.toContain(NOTE);
});

test("a card that differs from the rest says so itself", () => {
  let page = show(false, false, true);
  expect(said(page)).toBe(1);
  expect(page.querySelectorAll(".idea-src")).toHaveLength(1);
  expect(page.querySelector(".idea-src")!.textContent).toContain("A source");
  cleanup();
  page = show(true, true, false);
  expect(said(page)).toBe(1);
  expect(page.querySelector(".idea-list")!.textContent).toContain(NOTE);
});
