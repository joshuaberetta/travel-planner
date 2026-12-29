import { cleanup, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { money, readAmount } from "@/components/CostForm";
import { setLanguage } from "../../../i18n";
import Budget from "./Budget";

// The form's sending needs the whole app around it; what it holds doesn't.
vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form> }));

afterEach(() => { cleanup(); setLanguage("en-gb"); });

// As the server writes them (language.amount): what fills the box, and what the page then says.
const WRITTEN: [string, string, string][] = [
  ["en-gb", "2,500.00", "2,000.00"], ["fr", "2\u202f500,00", "2\u202f000,00"], ["es", "2.500,00", "2.000,00"], ["ar", "2,500.00", "2,000.00"],
];

test.each(WRITTEN)("everything else is written as on the other pages: %s", (lang, total, rest) => {
  setLanguage(lang, {});
  const { container } = render(
    <Budget trip="" month="December" currency="EUR" currencies={["EUR"]} total={total} lines={[{ category: "food", amount: "500" }]}
      categories={[{ value: "food", label: "Eating out" }]} suggest={{}} hint="" copies={[]} has back="/money/" />);
  expect(container.querySelector<HTMLInputElement>("#budget-total")!.value).toBe(total);
  expect(container.textContent!.replace(/[\u2066-\u2069]/g, "")).toContain(`Everything else: ${rest} EUR.`);
  expect(readAmount(money(2000))).toBe(2000);
});

test("a currency without cents has none", () => {
  expect(money(2000, "JPY")).toBe("2,000");
  expect(money(2000.5, "JPY")).toBe("2,000.50");
});
