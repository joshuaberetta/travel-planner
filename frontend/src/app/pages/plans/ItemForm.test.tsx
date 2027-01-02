import { cleanup, fireEvent, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { DjangoForm } from "@/components/Form";
import ItemForm from "./ItemForm";

// The form's sending needs the whole app around it; what it holds doesn't.
vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));

type F = DjangoForm["fields"][string];
const field = (name: string, more: Partial<F> = {}) => ({ name, html_name: name, id: `id_${name}`, label: name, type: "text", value: "", errors: [], help: "", required: false, choices: null, attrs: {}, ...more }) as unknown as F;
const pick = (name: string, value: string) => field(name, { type: "select", value, choices: [["", "None"], ["7", "Seven"], ["8", "Eight"]] } as Partial<F>);
const form = (stay: string) => {
  const list = [
    ...["title", "start_date", "end_date", "date_precision", "category", "link", "notes", "place_name", "place_city", "place_country", "place_lat", "place_lng"].map((n) => field(n)),
    pick("person", "7"), pick("stay", stay), pick("visibility", "7"), pick("trip", "8"),
  ];
  return { fields: Object.fromEntries(list.map((f) => [(f as unknown as { name: string }).name, f])), order: list.map((f) => (f as unknown as { name: string }).name), errors: [] } as unknown as DjangoForm;
};
const show = (stay: string) => render(<ItemForm kind="event" heading="Event" form={form(stay)} groups={[]} group_levels={[]} cancel="/" />).container;
const at = (el: HTMLElement, name: string) => el.querySelector<HTMLInputElement | HTMLSelectElement>(`[name=${name}]`)!;
afterEach(cleanup);

test("an event in a stay offers neither who sees it nor its trip", () => {
  const el = show("7");
  for (const [name, value] of [["visibility", "7"], ["trip", "8"]]) {
    expect(at(el, name).type).toBe("hidden");
    expect(at(el, name).value).toBe(value);  // still sent, as it was
    expect(el.querySelector(`label[for=id_${name}]`)).toBeNull();
  }
});

test("both come and go as a stay is chosen and taken off", () => {
  const el = show("");
  expect([at(el, "trip").tagName, at(el, "visibility").tagName]).toEqual(["SELECT", "SELECT"]);
  fireEvent.change(at(el, "stay"), { target: { value: "7" } });
  expect([at(el, "trip").type, at(el, "visibility").type]).toEqual(["hidden", "hidden"]);
  fireEvent.change(at(el, "stay"), { target: { value: "" } });
  expect([at(el, "trip").tagName, at(el, "visibility").tagName]).toEqual(["SELECT", "SELECT"]);
});

test("the only person there is isn't asked for, on an event as on a stay", () => {
  for (const kind of ["event", "stay"] as const) {
    const one = form("");
    one.fields.person = { ...one.fields.person, type: "select", value: "7", choices: [["7", "Kit"]] } as F;
    one.fields.visibility = { ...one.fields.visibility, choices: [["private", "Only me"], ["friends", "People I let follow me (at the level I chose)"]] } as F;
    one.fields.companions = field("companions");
    const el = render(<ItemForm kind={kind} heading="New" form={one} groups={[]} group_levels={[]} cancel="/" no_followers />).container;
    expect([at(el, "person").type, at(el, "person").value]).toEqual(["hidden", "7"]);
    expect(el.textContent).toContain("Nobody follows you yet");
    expect(el.textContent).not.toContain("at the level I chose");
    cleanup();
  }
});
