import { cleanup, fireEvent, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import People from "./People";

vi.mock("@/lib/router", async (real) => ({ ...(await real<object>()), Form: ({ children }: { children?: ReactNode }) => <form>{children}</form>, PostButton: ({ children }: { children?: ReactNode }) => <button>{children}</button> }));
afterEach(cleanup);

const urls = { follow: "/f", link: "/l", add_contact: "/people/contacts/new/", sharing: "/s", plans: "/p" };
const row = (id: number, name: string) => ({ id, person: { id, name, colour: "#123456" }, username: name, level: "location", url: "/x", level_url: "/x", remove_url: "/x", approve_url: "/x", known_url: "/x", follow_back_url: null });
const show = (more: object) => render(<People {...({ requests: [], only_me: 0, followers: [], following: [], pending: [], invites: [], invites_enabled: true, link: "", levels: [["location", "Location"]], contacts: [], known: [], urls, ...more } as unknown as Parameters<typeof People>[0])} />).container;
const headings = (page: HTMLElement) => [...page.querySelectorAll("h2")].map((h) => h.textContent);

test("someone new gets two choices, and no empty sections", () => {
  const page = show({});
  expect(headings(page)).toEqual([]);
  const [mine, theirs] = page.querySelectorAll<HTMLButtonElement>(".choices button");
  expect(mine.textContent).toContain("Let someone see my plans");
  fireEvent.click(mine);
  expect(headings(page)).toEqual(["Your follow link"]);
  fireEvent.click(theirs);
  expect(headings(page)).toEqual(["Follow someone"]);
  expect(page.textContent).toContain("Not on Vagemo?");
  fireEvent.click(theirs);
  expect(headings(page)).toEqual([]);
});

test("requests, then who you asked, then following, then contacts", () => {
  const seen = headings(show({
    requests: [row(1, "Robin")], pending: [{ id: "a1", name: "sam", url: "/x" }], following: [row(2, "Kit")], followers: [row(3, "Ana")],
    contacts: [{ id: 4, name: "Bo", colour: "#123456", stays: 0, based: "", linked: "" }], known: [{ country: "Chile", people: [] }],
  }));
  expect(seen[0]).toMatch(/request/i);
  expect(seen.slice(1)).toEqual(["Asked", "You follow", "Following you", "Contacts", "People I know, by place"]);
});
