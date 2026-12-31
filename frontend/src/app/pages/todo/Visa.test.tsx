import { cleanup, fireEvent, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { DjangoForm } from "@/components/Form";
import Visa from "./Visa";

vi.mock("@/lib/router", async (real) => ({
  ...(await real<object>()),
  Form: ({ children, ...rest }: { children?: ReactNode }) => <form {...rest}>{children}</form>,
  PostButton: ({ children }: { children?: ReactNode }) => <button type="button">{children}</button>,
}));
afterEach(cleanup);

const select = (name: string, value: string, choices: [string, string][]) => ({
  name, html_name: name, label: name, help: "", type: "select" as const, required: false, value, errors: [], attrs: {}, choices,
});
const form: DjangoForm = {
  errors: [], order: ["person", "passport"], prefix: "",
  fields: {
    person: select("person", "1", [["1", "You"], ["2", "Ana"], ["3", "Bo"]]),
    passport: select("passport", "AU", [["", "Not said"], ["AU", "Australia"], ["BR", "Brazil"]]),
    ...Object.fromEntries(["area", "type", "start", "end", "entries", "days", "note"].map((n) => [n, { ...select(n, "", []), type: "text" as const }])),
  },
};
const pick = (page: HTMLElement, name: string) => page.querySelector<HTMLSelectElement>(`select[name=${name}]`)!;

test("whose passport follows whose visa it is", () => {
  const page = render(<Visa heading="Add a visa" form={form} back="/visas/" delete="" passports={{ 1: "AU", 2: "BR", 3: "" }} />).container;
  expect(pick(page, "passport").value).toBe("AU");
  fireEvent.change(pick(page, "person"), { target: { value: "2" } });
  expect(pick(page, "passport").value).toBe("BR");
  // Someone whose nationality isn't known: not left at the one before.
  fireEvent.change(pick(page, "person"), { target: { value: "3" } });
  expect(pick(page, "passport").value).toBe("");
  fireEvent.change(pick(page, "person"), { target: { value: "1" } });
  expect(pick(page, "passport").value).toBe("AU");
});

test("a visa that is being changed keeps the passport it has", () => {
  const page = render(<Visa heading="Change a visa" form={form} back="/visas/" delete="/x/" passports={{}} />).container;
  fireEvent.change(pick(page, "person"), { target: { value: "2" } });
  expect(pick(page, "passport").value).toBe("AU");
});
