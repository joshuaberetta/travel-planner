import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

vi.mock("./ask", () => ({ ask: vi.fn() }));
import type { PageData, Shared } from "../types";
import { Form, SharedProvider, start } from "./router";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("a form says it is saving, and a second press sends nothing", async () => {
  let fail = (_: Error) => {};
  const sent = vi.fn(() => new Promise((_, no) => { fail = no; }));
  vi.stubGlobal("fetch", sent);
  const shared = { csrf: "x", messages: [] } as unknown as Shared;
  await start({ component: "account/Welcome", props: {}, url: "/", shared } as unknown as PageData);
  const { container } = render(<SharedProvider value={shared}><Form className="card form" action="/stays/new/"><button type="submit">Save</button></Form></SharedProvider>);
  const button = container.querySelector("button")!;
  fireEvent.click(button);
  expect(button.getAttribute("data-busy")).toBe("Saving…");
  fireEvent.click(button);
  expect(sent).toHaveBeenCalledTimes(1);
  // It didn't get there: the button works again.
  fail(new Error("offline"));
  await waitFor(() => expect(button.hasAttribute("data-busy")).toBe(false));
  fireEvent.click(button);
  expect(sent).toHaveBeenCalledTimes(2);
});
