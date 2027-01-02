import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Joined, MOST, remember, useSent, WAIT } from "./Joined";

const show = () => render(<Joined app="https://app.example" lang="en" />).container;
const again = (el: HTMLElement) => el.querySelector<HTMLButtonElement>("form button");
beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date("2027-01-02T10:00:00")); sessionStorage.clear(); location.hash = ""; });
afterEach(() => { cleanup(); vi.useRealTimers(); });

test("shows the address, and offers to send again once the server would", () => {
  remember(" ana@example.com ");
  const el = show();
  expect(el.querySelector("b")!.textContent).toBe("ana@example.com");
  expect(again(el)!.disabled).toBe(true);
  act(() => { vi.advanceTimersByTime(WAIT); });
  expect(again(el)!.disabled).toBe(false);
  expect(el.querySelector<HTMLInputElement>("[name=email]")!.value).toBe("ana@example.com");
});

test("after the last one of the day it says so instead", () => {
  for (let i = 0; i < MOST; i++) { remember("ana@example.com"); vi.advanceTimersByTime(WAIT); }
  const el = show();
  expect(again(el)).toBeNull();
  expect(el.textContent).toContain("3 times today");
});

test("another address starts afresh", () => {
  remember("ana@example.com");
  const el = show();
  fireEvent.click(el.querySelector('a[href="#join"]')!);
  expect(sessionStorage.length).toBe(0);
});

test("without the address kept it still answers", () => {
  expect(show().textContent).toContain("We've sent you an email with a link.");
});

test("the rest of the page makes way only for the answer", () => {
  location.hash = "#joined";
  const Page = () => { useSent(); return null; };
  render(<Page />);
  expect(document.documentElement.classList.contains("sent")).toBe(true);
  location.hash = "#join";
  act(() => { dispatchEvent(new HashChangeEvent("hashchange")); });
  expect(document.documentElement.classList.contains("sent")).toBe(false);
});
