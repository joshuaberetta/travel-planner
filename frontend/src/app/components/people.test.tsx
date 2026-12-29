import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";
import { soonest } from "../pages/Overlaps";
import { typing } from "./GroupFeed";
import { PeopleField } from "./PeopleField";
import { useSome } from "./some";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: ReturnType<typeof createRoot>, box: HTMLElement;
beforeEach(() => { box = document.createElement("form"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

const NAMES = ["Abel", "Bea", "Cato", "Dina", "Émile", "Fay", "Goran", "Hana", "Ines", "Jody", "Kofi", "Lian"];
const choices = NAMES.map((n, i) => [String(i + 1), n] as [string, string]);
const type = (el: HTMLInputElement, text: string) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, text);
  el.dispatchEvent(new Event("input", { bubbles: true }));
});
const inSight = () => [...box.querySelectorAll("label:not([hidden])")].map((l) => l.textContent!.trim());
const posted = () => new FormData(box as HTMLFormElement).getAll("with");

it("shows a box for each of a few people, and only the ticked ones of many", () => {
  act(() => root.render(<PeopleField legend="With" name="with" choices={choices.slice(0, 8)} />));
  expect(inSight()).toHaveLength(8);
  expect(box.querySelector("input[type=search]")).toBeNull();
  act(() => root.render(<PeopleField key="many" legend="With" name="with" choices={choices} value={["3"]} />));
  expect(inSight()).toEqual(["Cato"]);
  expect(posted()).toEqual(["3"]);
});

it("finds someone whatever the accents, and posts everyone ticked", () => {
  act(() => root.render(<PeopleField legend="With" name="with" choices={choices} value={["3"]} />));
  const search = box.querySelector<HTMLInputElement>("input[type=search]")!;
  act(() => search.focus());
  expect(inSight()).toHaveLength(12);
  type(search, "emi");
  expect(inSight()).toEqual(["Cato", "Émile"]);
  act(() => { search.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true })); });
  expect(posted()).toEqual(["3", "5"]);
  act(() => { document.body.dispatchEvent(new Event("pointerdown", { bubbles: true })); });
  expect(inSight()).toEqual(["Cato", "Émile"]);
});

function Some({ n }: { n: number }) {
  const { rows, search, more } = useSome(Array.from({ length: n }, (_, i) => `Person ${i + 1}`), (x) => x);
  return <>{search}<ul>{rows.map((r) => <li key={r}>{r}</li>)}</ul>{more}</>;
}
it("cuts a long list to ten, with a search and the rest a tap away", () => {
  const count = () => box.querySelectorAll("li").length;
  act(() => root.render(<Some n={7} />));
  expect([count(), box.querySelector("input"), box.querySelector("button")]).toEqual([7, null, null]);
  act(() => root.render(<Some n={60} />));
  expect(count()).toBe(10);
  type(box.querySelector("input")!, "person 5");
  expect(count()).toBe(15);  // 5, 15 to 45, and 50 to 59
  type(box.querySelector("input")!, "");
  act(() => box.querySelector("button")!.click());
  expect(count()).toBe(60);
});

it("knows when a name is being written after an @", () => {
  expect(typing("hello @li")).toBe("li");
  expect(typing("@")).toBe("");
  expect(typing("mail me at a@b")).toBeNull();
  expect(typing("@lian ")).toBeNull();
});

it("puts overlaps soonest first, whoever they are with", () => {
  const friend = (id: number, name: string, ...starts: string[]) => ({ person: { id, name, colour: "#888" }, overlaps: starts.map((start, i) => ({ id: id * 10 + i, start })) });
  const rows = soonest([friend(1, "Bea", "2027-03-01", "2027-06-01"), friend(2, "Abel", "2027-02-01", "2027-03-01")] as never);
  expect(rows.map((r) => [r.friend.person.name, r.start])).toEqual([["Abel", "2027-02-01"], ["Abel", "2027-03-01"], ["Bea", "2027-03-01"], ["Bea", "2027-06-01"]]);
});
