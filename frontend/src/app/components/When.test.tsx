import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import type { DjangoForm } from "./Form";
import { When } from "./When";

const field = (name: string, value: string, type = "date") => ({
  name, html_name: name, label: name, type, value, errors: [], help: "", required: true, attrs: {},
  ...(type === "select" && { choices: [["exact", "Exact"], ["month", "Month only"]] }),
});
const show = (start: string, end: string, precision: string) => render(<form><When form={{
  fields: { start_date: field("start_date", start), end_date: field("end_date", end), date_precision: field("date_precision", precision, "select") },
  order: [], errors: [],
} as unknown as DjangoForm} /></form>).container;
const sent = (el: HTMLElement) => Object.fromEntries(new FormData(el.querySelector("form")!));
const pick = (el: HTMLElement, name: string, value: string) => fireEvent.change(el.querySelector(`[name=${name}], [aria-label="${name}"]`)!, { target: { value } });
afterEach(cleanup);

test("month only asks for one month and sends its first and last day", () => {
  const el = show("", "", "exact");
  pick(el, "date_precision", "month");
  expect(el.querySelectorAll("input[type=date]").length).toBe(0);
  pick(el, "Year", "2028");
  pick(el, "Month", "02");
  expect(sent(el)).toEqual({ date_precision: "month", start_date: "2028-02-01", end_date: "2028-02-29" });
  pick(el, "Year", "2027");
  expect(sent(el).end_date).toBe("2027-02-28");
});

test("days typed before become their month, and come back with the two dates", () => {
  const el = show("2027-04-10", "2027-04-20", "exact");
  pick(el, "date_precision", "month");
  expect(sent(el)).toMatchObject({ start_date: "2027-04-01", end_date: "2027-04-30" });
  pick(el, "date_precision", "exact");
  expect(el.querySelector<HTMLInputElement>("[name=start_date]")!.value).toBe("2027-04-01");
});

test("what was saved over several months stays as it was", () => {
  const el = show("2027-04-01", "2027-06-30", "month");
  expect(el.querySelectorAll("fieldset").length).toBe(2);
  expect(sent(el)).toMatchObject({ start_date: "2027-04-01", end_date: "2027-06-30" });
});

test("the hint about guessing dates is not there for a month", () => {
  const hint = { ...field("date_precision", "exact", "select"), help: "give your best guess" };
  const el = render(<form><When form={{ fields: { start_date: field("start_date", ""), end_date: field("end_date", ""), date_precision: hint }, order: [], errors: [] } as unknown as DjangoForm} /></form>).container;
  expect(el.textContent).toContain("best guess");
  pick(el, "date_precision", "month");
  expect(el.textContent).not.toContain("best guess");
  pick(el, "date_precision", "exact");
  expect(el.textContent).toContain("best guess");
});
