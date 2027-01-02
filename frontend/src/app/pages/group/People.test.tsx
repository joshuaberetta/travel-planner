import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import type { Member } from "@/components/GroupBits";
import { answer, asked } from "@/lib/ask";
import People from "./People";

afterEach(() => { answer(false); cleanup(); });

const who = (id: number, name: string, role: Member["role"], you = false) =>
  ({ id, name, role, you, handle: name.toLowerCase(), role_label: role, part: "", blocked: false, colour: "#888" }) as unknown as Member;

const page = () => render(
  <People trip={{ code: "abc", title: "Lakes" }} me={{ member: 1, role: "organiser", can_manage: true, owner: true }}
    members={[who(1, "Alex", "organiser", true), who(2, "Bo", "co_organiser"), who(3, "Kit", "member")]}
    pending={null} pending_count={0} room={0} max={20} form={null} urls={{ trip: "/t/", me: "/m/", self: "/s/" }} />).container;

test("handing over says so on the button, and Cancel comes first", () => {
  const box = page();
  const press = (words: string, n = 0) => {
    answer(false);
    fireEvent.click([...box.querySelectorAll("button")].filter((b) => b.textContent === words)[n]);
    return asked();
  };
  // From the co-organiser's name under "You", and from an ordinary member's menu.
  for (const question of [press("Bo"), press("Hand over the trip", 1)]) {
    expect(question).toMatchObject({ act: "Hand over the trip", danger: true });
  }
});

test("one menu is open at a time, and Escape closes it", () => {
  const box = page();
  const [bo, kit] = box.querySelectorAll<HTMLDetailsElement>("details.g-menu");
  const open = (menu: HTMLDetailsElement) => act(() => { menu.open = true; fireEvent(menu, new Event("toggle")); });
  open(bo);
  open(kit);
  expect([bo.open, kit.open]).toEqual([false, true]);
  fireEvent.keyDown(document.body, { key: "Escape" });
  expect(kit.open).toBe(false);
  expect(document.activeElement).toBe(kit.querySelector("summary"));
});
