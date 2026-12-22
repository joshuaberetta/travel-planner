// The homepage in the browser. The HTML is already there (pre-rendered by
// scripts/build-site.mjs, one page a language), so the page reads without
// this; it adds the menu, the monthly/yearly switch, the lines demo and the
// animations.
import { hydrateRoot } from "react-dom/client";
import { LANGUAGES, loadLanguage } from "../i18n";
import Home from "./Home";
import "./site.css";

const catalogues = import.meta.glob("../i18n/site/*.json", { import: "default" });
const page = LANGUAGES.find((l) => l.short === document.documentElement.lang) ?? LANGUAGES[0];
void loadLanguage(page.code, catalogues).then(() => hydrateRoot(document.getElementById("root")!, <Home />));
