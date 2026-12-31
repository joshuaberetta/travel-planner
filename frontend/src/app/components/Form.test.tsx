import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import type { FieldData } from "@/types";
import { Field } from "./Form";

afterEach(cleanup);

const answer = (value: string, errors: string[]): FieldData => ({
  name: "note", html_name: "note", label: "Note", help: "", type: "text", required: false, value, errors, attrs: {},
});
const said = (page: HTMLElement) => [...page.querySelectorAll(".error")].map((e) => e.textContent);

test("a field refused twice says so both times", () => {
  const { container: page, rerender } = render(<Field field={answer("one", ["No numbers."])} />);
  expect(said(page)).toEqual(["No numbers."]);
  // Changed: the complaint was about what was sent, so it goes.
  fireEvent.change(page.querySelector("input")!, { target: { value: "two" } });
  expect(said(page)).toEqual([]);
  expect(page.querySelector(".has-error")).toBeNull();
  // Sent again and refused again, for the same reason: a new answer, so it is said again.
  rerender(<Field field={answer("two", ["No numbers."])} />);
  expect(said(page)).toEqual(["No numbers."]);
  fireEvent.change(page.querySelector("input")!, { target: { value: "three" } });
  expect(said(page)).toEqual([]);
  rerender(<Field field={answer("three", [])} />);
  expect(said(page)).toEqual([]);
});
