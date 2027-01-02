import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { Assistant, SentFile } from "@/lib/assistant";
import { FileCard } from "./ChatFiles";

afterEach(cleanup);

const entry = (n: number, more = {}) => ({ to: `expense:${n}`, kind: "expense" as const, label: `Lunch ${n}`, when: "42.50 EUR", url: `/e/${n}/`, differs: [], ...more });
const file = (offer: object): SentFile => ({
  id: 7, name: "r.jpg", there: true, what: "receipt", url: "/f/7/", pdf: false,
  offers: [{ n: 0, for: "expense", title: "Tasca Exemplo", details: [], look: [], options: [], already: [], can_add: true, form: "/money/new/?file=7&offer=0", done: null, ...offer }],
});
const show = (sent: SentFile) => {
  const putFile = vi.fn().mockResolvedValue(true);
  const entries = vi.fn().mockResolvedValue([entry(9)]);
  render(<FileCard assistant={{ busy: false, putFile, dropFile: vi.fn(), entries } as unknown as Assistant} file={sent} several={false} />);
  return putFile;
};

test("a new one is added at a tap, or opened in the form first", () => {
  const put = show(file({}));
  expect(put).not.toHaveBeenCalled();
  expect(screen.getByText("Change it first").getAttribute("href")).toContain("file=7");
  fireEvent.click(screen.getByText("Yes, add the expense"));
  expect(put).toHaveBeenCalledWith(7, { to: "new", offer: 0, update: false });
});

test("several that fit are asked about, and none of them is an answer too", () => {
  const put = show(file({ options: [entry(1), entry(2)] }));
  fireEvent.click(screen.getByText("None of these"));
  expect(screen.queryByText("Lunch 1")).toBeNull();
  fireEvent.click(screen.getByText("Yes, add the expense"));
  expect(put).toHaveBeenCalledWith(7, { to: "new", offer: 0, update: false });
});

test("what differs is shown, and both ways are theirs to choose", () => {
  const put = show(file({ options: [entry(1, { differs: [{ what: "Date", saved: "1 May", file: "2 May" }] })] }));
  expect(screen.getByText("2 May")).toBeTruthy();
  fireEvent.click(screen.getByText("Attach, keep what I saved"));
  expect(put).toHaveBeenLastCalledWith(7, { to: "expense:1", offer: 0, update: false });
  fireEvent.click(screen.getByText("Attach and take over the file's details"));
  expect(put).toHaveBeenLastCalledWith(7, { to: "expense:1", offer: 0, update: true });
});

test("one that couldn't be read goes on an entry from the list", async () => {
  const put = show({ ...file({}), what: "other", offers: [] });
  expect(screen.getByText("New booking").getAttribute("href")).toBe("/bookings/new/?file=7");
  fireEvent.click(screen.getByText("Choose an entry"));
  fireEvent.click(await screen.findByText("Lunch 9"));
  expect(put).toHaveBeenCalledWith(7, { to: "expense:9" });
});

test("one that was taken off its entry since isn't said to be there", () => {
  show({ ...file({}), there: false, offers: [{ n: 0, done: entry(1, { kind: "booking" }), removed: true }] });
  expect(screen.getByText("The file was removed from this booking:")).toBeTruthy();
  expect(screen.getByText("Lunch 1").closest("a")!.getAttribute("href")).toBe("/e/1/");
  expect(document.querySelector(".done")).toBeNull();
});
