import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import Vaccinations, { type Going } from "./Vaccinations";
import { setLanguage } from "../../../i18n";

afterEach(cleanup);

const trip = (country: string, more: Partial<Going> = {}): Going => ({
  country, dates: "1–10 Feb 2027", url: `/stays/${country}/`, checked: "", tried: "", failed: "", note: "", incomplete: false, under_way: false, needs: [], sources: [], ...more,
});
const show = (trips: Going[], research = "/details/#research") => render(
  <Vaccinations locked={false} vaccines={[]} trips={trips} new="/new/" research={research} official="https://who.example.org/" />).container;

test("a search that found nothing says so with its day, and not that nobody looked", () => {
  const page = show([trip("Ghana", { tried: "31 Dec 2026" }), trip("Nauru", { tried: "31 Dec 2026" }), trip("Kenya")]);
  const text = page.textContent!;
  expect(text).toContain("Looked up on 31 Dec 2026, no official source found: Ghana, Nauru. Check the government's own site.");
  expect(text).toContain("Not checked");
  // The one nobody looked for is still offered to research, and only that one.
  expect(text).toContain("Not looked up yet, so this says nothing about what they ask for: Kenya.");
  expect(page.querySelectorAll(".vx-list .card")).toHaveLength(0);  // none reads as looked up
});

test("a trip under way is marked", () => {
  const page = show([trip("Kenya", { checked: "20 Dec 2026", under_way: true })]);
  expect(page.querySelector(".vx-top")!.textContent).toContain("under way");
});

test("that shared notes are in English is said in other languages only", () => {
  const trips = [trip("Kenya", { checked: "20 Dec 2026" })];
  expect(show(trips).textContent).not.toContain("are in English");
  setLanguage("es", {});
  try { expect(show(trips).textContent).toContain("are in English"); } finally { setLanguage("en-gb"); }
});

test("a look-up that broke off is said, and a list that may not be complete too", () => {
  const page = show([
    trip("Nauru", { failed: "31 Dec 2026" }),
    trip("Ghana", { checked: "31 Dec 2026", incomplete: true, note: "Malaria tablets are advised for most travellers." }),
  ]);
  const text = page.textContent!;
  expect(text).toContain("The last look-up didn't finish: Nauru. The next research run tries again.");
  expect(text).not.toContain("Not looked up yet");
  expect(text).toContain("This list may not be complete");
  expect(text).toContain("Malaria tablets are advised");
  // Every list that was looked up ends the same way, complete or not.
  expect(text.match(/A travel clinic may advise others for your trip\./g)).toHaveLength(1);
});
