import { render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { back, list, monthName, route, setLanguage, T, t, tn } from ".";
import ar from "./locales/ar.json";
import es from "./locales/es.json";
import fr from "./locales/fr.json";

const words = {
  Open: "Ouvrir",
  "Hello {name}": "Bonjour {name}",
  "{n} nights": { one: "{n} nuit", many: "{n} de nuits", other: "{n} nuits" },
  "Read <a>the guide</a>, {name}": "{name}, lisez <a>le guide</a>",
};

describe("languages", () => {
  afterEach(() => setLanguage("en-gb"));

  it("shows English without a catalogue, less the translators' notes", () => {
    expect(t("Open##status")).toBe("Open");
    expect(tn("{n} night", "{n} nights", 1)).toBe("1 night");
    expect(tn("{n} night", "{n} nights", 1200)).toBe("1,200 nights");
  });

  it("translates, and falls back to English", () => {
    setLanguage("fr", words);
    expect(t("Hello {name}", { name: "Ana" })).toBe("Bonjour Ana");
    expect(t("Not there")).toBe("Not there");
    expect(tn("{n} night", "{n} nights", 0)).toBe("0 nuit"); // French counts 0 as one
    expect(tn("{n} night", "{n} nights", 2)).toBe("2 nuits");
    expect(list(["a", "b", "c"])).toBe("a, b et c");
    expect(monthName(7)).toBe("août");
  });

  it("puts elements where the translation wants them", () => {
    setLanguage("fr", words);
    const { container } = render(<T text="Read <a>the guide</a>, {name}" a={<a href="/x" />} name="Ana" />);
    expect(container.innerHTML).toBe('Ana, lisez <a href="/x">le guide</a>');
  });

  it("points arrows the way the language reads", () => {
    expect(route(["Fes", "Rabat"])).toBe("Fes → Rabat");
    setLanguage("ar", {});
    expect(route(["Fes", "Rabat"]).replace(/[\u2068\u2069]/g, "")).toBe("Fes ← Rabat");
    expect(back()).toBe("→");
  });

  it("has the same texts in every catalogue, all filled in", () => {
    const keys = Object.keys(fr);
    for (const catalogue of [fr, es, ar]) {
      expect(Object.keys(catalogue)).toEqual(keys);
      const gaps = Object.entries(catalogue).filter(([, v]) => (typeof v === "string" ? !v : Object.values(v).some((s) => !s)));
      expect(gaps.map(([k]) => k)).toEqual([]);
    }
  });
});
