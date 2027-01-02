import { cleanup, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import PartnerChoose from "./PartnerChoose";
import Partners from "./Partners";

// The form's sending needs the whole app around it; what it holds doesn't.
vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));
afterEach(cleanup);

const stay = { kind: "stay" as const, id: 4, label: "Spring break", dates: "3–9 May", private: true };
const plain = (el: HTMLElement) => el.textContent!.replace(/[\u2066-\u2069]/g, "");

test("nothing is ticked at first", () => {
  const { container } = render(<PartnerChoose name="Robin" here="/x/" cancel="/partners/" stays={[stay]} trips={[]} preview={[]} />);
  const boxes = [...container.querySelectorAll<HTMLInputElement>("input[type=checkbox]")];
  expect(boxes.map((b) => b.checked)).toEqual([false]);
});

test("the notes are shown before anything opens", () => {
  const { container } = render(<PartnerChoose name="Robin" here="/x/" cancel="/partners/" stays={[]} trips={[]}
    preview={[{ ...stay, notes: "Ask about the bikes", events: [], bookings: [], companions: [], kept: 1 }]} />);
  expect(plain(container)).toContain("Ask about the bikes");
  expect(plain(container)).toContain("1 event marked “Only me” stays hidden.");
  expect(container.querySelector<HTMLInputElement>("input[name=stay]")!.value).toBe("4");
});

test("only the one who was asked can agree to one shared stay", () => {
  const merge = { id: 1, name: "Robin", keep_mine: true, keep: stay, drop: stay };
  const page = (by_me: boolean) => plain(render(<Partners partners={[]} asked_me={[]} asked={[]} can_ask={[]} doubles={[]} merges={[{ ...merge, by_me }]} act="/x/" />).container);
  expect(page(false)).toContain("Agree");
  cleanup();
  expect(page(true)).not.toContain("Agree");
});
