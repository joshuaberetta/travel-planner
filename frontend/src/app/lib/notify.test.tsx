// @vitest-environment jsdom
import { act, render } from "@testing-library/react";
import { expect, test } from "vitest";
import { notify, takeNotes, useRouter } from "./router";

const Seen = () => <p>{useRouter()?.notes ?? 0}</p>;

test("a message raised in the browser is shown at once, with no new page", () => {
  const { container } = render(<Seen />);
  act(() => notify("Link copied.", "success"));
  expect(container.textContent).toBe("1"); // the page was drawn again, so it can take the message
  expect(takeNotes()).toEqual([{ level: "success", text: "Link copied." }]);
});
