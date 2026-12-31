import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";
import { SharedProvider } from "@/lib/router";
import Starred, { type Place } from "./Starred";

vi.mock("../../lib/world", async (actual) => ({ ...(await actual<object>()), loadFlatWorld: () => new Promise(() => { /* no outlines here */ }) }));
// Taken down after each test: work React still has waiting must not outlive the page it is for.
afterEach(cleanup);

const place = (id: number, lng: number, lat: number, more: Partial<Place> = {}): Place => ({
  id, title: `Spot ${id}`, city: "", country: "PT", country_name: "Portugal", kind: "eat", kind_label: "Eat", note: "", link: "", map_link: "https://maps.example/",
  lng, lat, been: true, lists: [], ...more,
});
const near = [place(1, -9.1, 38.7, { lists: [5] }), place(2, -9.2, 38.8, { been: false })];
const page = (places: Place[]) => <SharedProvider value={{ user: null, csrf: "" } as never}><Starred places={places} kinds={[["eat", "Eat"], ["do", "Do"]]} countries={[]} urls={{ tips: "/tips/" }}
  lists={[{ id: 5, name: "Made-up list", intro: "", count: 1, shared: false, link: "" }]} /></SharedProvider>;

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", class { observe() { /* never resized */ } disconnect() { /* nothing to stop */ } });
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() { /* never */ }, removeEventListener() { /* never */ } }));
  Element.prototype.scrollIntoView = () => { /* no layout */ };
});
beforeEach(() => {
  vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(500);
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(320);
});

const at = (c: HTMLElement) => c.querySelector(".world")!.getAttribute("transform");

test("the map frames its places again when something else is chosen, and only then", () => {
  const { container: c, getByLabelText, getByRole, rerender } = render(page(near));
  let was = at(c);
  for (const [label, value] of [["List", "5"], ["List", "all"], ["Been?", "no"], ["Been?", ""]]) {
    fireEvent.change(getByLabelText(label, { selector: ".st-filters select" }), { target: { value } });
    expect(at(c), `${label} ${value}`).not.toBe(was);
    was = at(c);
  }
  // Moved by hand: it stays there when a place is changed.
  fireEvent.click(getByRole("button", { name: "Zoom in" }));
  expect(at(c)).not.toBe(was);
  was = at(c);
  rerender(page([{ ...near[0], note: "Go early" }, near[1]]));
  expect(at(c)).toBe(was);
});

test("a place added outside the view brings it in, one inside leaves the map alone", () => {
  const { container: c, rerender } = render(page(near));
  const was = at(c);
  const inside = [place(3, -9.15, 38.75), ...near];
  rerender(page(inside));
  expect(at(c)).toBe(was);
  rerender(page([place(4, 2.1, 41.4), ...inside]));
  expect(at(c)).not.toBe(was);
});
