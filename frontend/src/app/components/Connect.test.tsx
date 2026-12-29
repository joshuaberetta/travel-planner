import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ConnectSteps } from "./Connect";

afterEach(cleanup);

test("three steps for each assistant, above the address, which copies on a tap", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  const { container } = render(<ConnectSteps address="https://example.com/mcp" />);
  const lists = [...container.querySelectorAll("ol")];
  expect(lists.map((ol) => ol.children.length)).toEqual([3, 3]);
  expect(container.textContent).toContain("We haven't tried ChatGPT with Vagemo yet");
  const box = screen.getByLabelText("Connector address");
  expect(lists[1].compareDocumentPosition(box) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  fireEvent.click(box);
  expect(writeText).toHaveBeenCalledWith("https://example.com/mcp");
  expect(await screen.findByText("Copied")).toBeTruthy();
});
