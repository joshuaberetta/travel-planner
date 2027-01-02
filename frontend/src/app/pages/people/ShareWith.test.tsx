import { cleanup, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import ShareWith from "./ShareWith";

vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));
afterEach(cleanup);

const item = (id: number, shown: string) => ({ kind: "stay", id, title: `Stay ${id}`, url: "/x", dates: "1 May", shown });
const show = (more: object) => render(<ShareWith {...({ name: "Robin", items: [item(1, ""), item(2, "friends")], level: "details", levels: [["busy", "Busy"], ["details", "Details"]], trips: [{ id: 5, title: "Home", pot: true }], copy: 2, urls: { back: "/b", people: "/p" }, ...more } as unknown as Parameters<typeof ShareWith>[0])} />).container;

test("nothing is ticked or chosen beforehand, and what is shown already has no box", () => {
  const page = show({});
  const boxes = [...page.querySelectorAll<HTMLInputElement>("input[type=checkbox]")];
  expect(boxes.map((b) => [b.name, b.checked])).toEqual([["stay", false], ["copy", false]]);
  expect(page.querySelector<HTMLSelectElement>("[name=trip]")!.value).toBe("");
  expect(page.querySelector<HTMLSelectElement>("[name=level]")!.value).toBe("details");
  expect(page.textContent).toContain("Already shown to everyone you let follow you");
  expect(page.textContent).toContain("This can't be taken back");
});

test("someone who doesn't follow yet has no level to choose", () => {
  const page = show({ items: [item(1, ""), item(2, "people")], level: "", trips: [], copy: 0 });
  expect(page.textContent).toContain("They'll see it once they follow you");
  expect(page.textContent).not.toContain("Already shown");
  expect(page.querySelector("select")).toBeNull();
  expect(page.textContent).toContain("doesn't follow you yet");
});
