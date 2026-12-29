import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, expect, test } from "vitest";
import { Receipt, Receipts } from "./Receipt";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
});

test("a picture opens large over the page and has its download there", () => {
  render(<Receipt file={{ url: "/r/1/", name: "a.jpg", width: 380, height: 502 }} alt="Receipt 1 for Dinner" look="page" />);
  expect(screen.queryByText("Download")).toBeNull();
  fireEvent.click(screen.getByAltText("Receipt 1 for Dinner"));
  expect(screen.getByText("Download").closest("a")!.getAttribute("download")).toBe("a.jpg");
  expect(screen.getByLabelText("Make it larger")).toBeTruthy();
});

test("a PDF is a file to download and a missing file says so", () => {
  render(<Receipts of="Dinner" list={[{ url: "/r/1/", name: "bill.pdf", pdf: true }, { url: "/r/2/", width: 0, height: 0 }, { url: "/r/3/", width: 9, height: 9 }]} />);
  expect(screen.getByText("bill.pdf").closest("a")!.getAttribute("download")).toBe("bill.pdf");
  expect(screen.getByText("This receipt can't be shown")).toBeTruthy();
  act(() => { fireEvent.error(screen.getByAltText("Receipt 3 for Dinner")); });
  expect(screen.getAllByText("This receipt can't be shown")).toHaveLength(2);
});
