import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { OwedList, type Owed } from "./OwedList";

const item = (id: number, more: Partial<Owed> = {}): Owed => ({
  id, date: "3 Dec", description: `Train ${id}`, amount: "40.00 EUR", claimed: false, status: "", work_for: "Kiln club", details: "",
  receipts: 0, url: `/money/${id}/`, edit_url: `/money/${id}/edit/`, ...more,
});
afterEach(cleanup);

test("a tap anywhere on a card ticks its box once, and again unticks it", () => {
  const { container } = render(<OwedList items={[item(1), item(2)]} />);
  const card = container.querySelector<HTMLElement>("li > label")!;
  const [box, other] = [...container.querySelectorAll<HTMLInputElement>("input")];
  const spots = [card, card.querySelector("b")!, screen.getAllByText("40.00 EUR")[0], screen.getAllByText("Not asked for yet")[0], screen.getAllByText("No receipt")[0], box];
  for (const spot of spots) {
    spot.click();
    expect(box.checked, spot.textContent ?? "").toBe(true);
    spot.click();
    expect(box.checked, spot.textContent ?? "").toBe(false);
  }
  expect(other.checked).toBe(false);
  // Nothing of the card is outside the label.
  expect(card.parentElement!.children).toHaveLength(1);
});

test("its link only opens the cost", () => {
  const { container } = render(<OwedList items={[item(1)]} />);
  const link = screen.getByRole("link", { name: "Details: Train 1" });
  const opened = vi.fn((ev: Event) => ev.preventDefault());
  link.addEventListener("click", opened);
  link.click();
  expect(opened).toHaveBeenCalledTimes(1);
  expect(container.querySelector("input")!.checked).toBe(false);
});

test("the box can be reached by keyboard and is named by what it is for", () => {
  render(<OwedList items={[item(1)]} />);
  const box = screen.getByRole("checkbox", { name: /^Train 1 3 Dec\s*Kiln club$/ });
  box.focus();
  expect(document.activeElement).toBe(box);
});
