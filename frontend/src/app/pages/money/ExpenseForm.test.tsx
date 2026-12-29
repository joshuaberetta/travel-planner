import { cleanup, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { FieldData } from "@/types";
import ExpenseForm from "./ExpenseForm";

vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));
afterEach(cleanup);

const PEOPLE: [string, string][] = [["7", "Alex"], ["8", "Robin"]];
const field = (name: string, value: unknown, more: Partial<FieldData> = {}) => ({ name, html_name: name, label: name, help: "", type: "text", required: false, value, errors: [], attrs: {}, ...more }) as unknown as FieldData;
const select = (name: string, value: string, ...choices: string[]) => field(name, value, { type: "select", choices: ["", ...choices].map((c) => [c, c || "none"]) as never });
const people = (name: string, value: string[] = []) => field(name, value, { type: "checkboxes", choices: PEOPLE as never });

/** A new expense, as the server describes it, and what a test changes. */
function form(values: Record<string, unknown> = {}, errors: Record<string, string[]> = {}) {
  const fields: FieldData[] = [
    ...["description", "actual", "date", "own_category", "planned", "covers_from", "covers_to", "work_for", "work_part", "back_from", "back_part", "back_got", "back_date",
      "split_ways", "split_unnamed_back", "split_unnamed_lost", "given_amount", "given_table", "given_treated", "notes", "purpose", "work_event", "attendees", "charged", "charged_currency", "rate"].map((n) => field(n, "")),
    field("split_parts", "{}"), field("is_work", false, { type: "checkbox" }),
    select("currency", "EUR", "EUR"), select("category", "food", "food"), select("claim", "", "claimed"), select("given", "", "treat"), select("split_mode", "equal", "equal", "shares"),
    select("paid_by", "1", "1", "7"), select("trip", "", "3"), select("stay", "", "4"), select("booking", "", "5"), select("bucket", "", "6"),
    people("split_with"), people("settled_with"), people("lost_with"),
  ];
  for (const f of fields) { if (f.name in values) f.value = values[f.name] as never; f.errors = errors[f.name] ?? []; }
  return { fields: Object.fromEntries(fields.map((f) => [f.name, f])), order: fields.map((f) => f.name), errors: [], prefix: "" } as never;
}
const show = (values = {}, errors = {}) => render(<ExpenseForm heading="Expense" form={form(values, errors)} me="1" cancel="/money/" delete_url={null} />).container;
const fold = (page: HTMLElement) => page.querySelector<HTMLDetailsElement>("details.expense-more")!;
const outside = (page: HTMLElement) => [...page.querySelectorAll<HTMLInputElement>("form [name]")].filter((el) => !fold(page).contains(el)).map((el) => el.name);

test("five things first, the rest in one closed fold", () => {
  const page = show();
  expect(outside(page)).toEqual(["description", "actual", "currency", "date", "category"]);
  expect(fold(page).open).toBe(false);
  expect(page.querySelectorAll("form details")).toHaveLength(1);
});

test("what it is added from stays in sight, with the fold closed", () => {
  const page = show({ trip: "3", bucket: "6" });
  expect(outside(page)).toEqual(["description", "actual", "currency", "date", "category", "trip", "bucket"]);
  expect(fold(page).open).toBe(false);
});

test.each([["notes", "x"], ["is_work", true], ["claim", "claimed"], ["split_with", ["7"]], ["planned", "10"], ["given", "treat"], ["paid_by", "7"], ["covers_from", "2026-12-01"]])("the fold opens when %s is filled", (name, value) => {
  expect(fold(show({ [name]: value })).open).toBe(true);
});

test("the fold opens when a field in it is refused", () => {
  expect(fold(show({}, { covers_to: ["This is before the day it starts."] })).open).toBe(true);
});

test("everything an old expense holds goes back when it is saved", () => {
  const held: Record<string, unknown> = {
    description: "Dinner", actual: "120", currency: "EUR", date: "2026-12-01", category: "food", own_category: "Team", planned: "100", covers_from: "2026-12-01", covers_to: "2026-12-02",
    is_work: true, work_for: "A client", work_part: "60", claim: "claimed", back_got: "20", back_date: "2026-12-20", paid_by: "1", split_with: ["7", "8"], split_mode: "shares", split_parts: "me: 2, 7: 1, 8: 1",
    settled_with: ["7"], lost_with: ["8"], given: "treat", given_amount: "5", given_table: "3", given_treated: "1", trip: "3", stay: "4", booking: "5", bucket: "6", notes: "A note",
    purpose: "Meeting", work_event: "Fair", attendees: "Kit", charged: "130", charged_currency: "EUR", rate: "1.08",
  };
  const sent = new FormData(show(held).querySelector("form")!);
  for (const [name, value] of Object.entries(held)) {
    if (Array.isArray(value)) expect(sent.getAll(name), name).toEqual(value);
    else if (name === "split_parts") expect(sent.get(name)).toBe("me: 2; 7: 1; 8: 1");
    else expect(sent.get(name), name).toBe(value === true ? "on" : value);
  }
});
