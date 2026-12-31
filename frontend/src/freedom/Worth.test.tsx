import { cleanup, fireEvent, render } from "@testing-library/react";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import Worth from "./Worth";

const shared = { messages: [] as { level: string; text: string }[] };
vi.mock("@/lib/router", async (real) => ({
  ...(await real<object>()),
  useShared: () => shared,
  Form: ({ children, keepScroll: _k, ...rest }: { children?: ReactNode; keepScroll?: boolean }) => <form {...rest} onSubmit={(ev) => ev.preventDefault()}>{children}</form>,
  PostButton: ({ children }: { children?: ReactNode }) => <button type="button">{children}</button>,
}));
afterEach(() => { cleanup(); shared.messages = []; });

const account = (code: string, name: string) => ({
  code, name, currency: "EUR", kind: "cash", kind_label: "Cash", counts: true, locked_until: "", locked_label: "", closed: false, used: false,
});
type Props = ComponentProps<typeof Worth>;
const props = (holdings: Props["holdings"]): Props => ({
  checks: [], currency: "EUR", check_url: "/c/", not_shown: 0, check_due: false, goal: null, goal_url: "/g/", closed_goals: [],
  import_url: "/i/", imports: [], holdings, kinds: [["cash", "Cash"], ["invested", "Invested"]], currencies: ["EUR"], home: "EUR", account_url: "/a/",
});
const typed = (page: HTMLElement) => page.querySelector<HTMLInputElement>("form input[name=name]");
const adding = (page: HTMLElement) => {
  fireEvent.click([...page.querySelectorAll("button")].find((b) => b.textContent === "Add an account")!);
  fireEvent.change(typed(page)!, { target: { value: "Half typed" } });
};

test("moving an account leaves a half-filled form as it is", () => {
  const { container: page, rerender } = render(<Worth {...props([account("a", "One"), account("b", "Two")])} />);
  adding(page);
  // Another account moved up: the accounts come back in another order.
  rerender(<Worth {...props([account("b", "Two"), account("a", "One")])} />);
  expect(typed(page)!.value).toBe("Half typed");
});

test("its own save closes it, also when nothing was altered", () => {
  const held = [account("a", "One"), account("b", "Two")];
  const { container: page, rerender } = render(<Worth {...props(held)} />);
  adding(page);
  fireEvent.submit(typed(page)!.form!);
  rerender(<Worth {...props(held.map((h) => ({ ...h })))} />);
  expect(typed(page)).toBeNull();
});

test("a save that was refused keeps what was typed", () => {
  const held = [account("a", "One")];
  const { container: page, rerender } = render(<Worth {...props(held)} />);
  adding(page);
  fireEvent.submit(typed(page)!.form!);
  shared.messages = [{ level: "error", text: "There is one of that name." }];
  rerender(<Worth {...props(held.map((h) => ({ ...h })))} />);
  expect(typed(page)!.value).toBe("Half typed");
});
