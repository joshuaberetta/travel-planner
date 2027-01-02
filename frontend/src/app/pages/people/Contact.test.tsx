import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import Contact from "./Contact";

vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));
afterEach(cleanup);

test("nobody is chosen to link beforehand, and what opens is said before the button", () => {
  const choices = [{ id: 1, name: "Robin", opens: 2 }, { id: 2, name: "Sam", opens: 0 }];
  render(<Contact {...({ heading: "Edit", form: { errors: [], fields: {}, order: [] }, invite: null, cancel: "/p", linked: { url: "/l", name: "R", account: "", share: "", stays: 0, shared: false, choices } } as unknown as Parameters<typeof Contact>[0])} />);
  const [who, link] = [screen.getByLabelText<HTMLSelectElement>("Their account"), screen.getByRole<HTMLButtonElement>("button", { name: "Link" })];
  expect([who.value, link.disabled]).toEqual(["", true]);
  fireEvent.change(who, { target: { value: "1" } });
  expect(link.disabled).toBe(false);
  expect(screen.getByRole("status").textContent).toContain("2 plans with them open straight away");
  fireEvent.change(who, { target: { value: "2" } });
  expect(screen.queryByRole("status")).toBeNull();
});
