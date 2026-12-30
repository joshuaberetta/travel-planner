/* Net worth and the freedom goal: a script of its own. Only the server names it,
   to the people invited (travel/plug.py), so the app that everyone loads holds
   none of its pages or words. */
import type { Outside } from "@/lib/router";
import { addWords, type Catalogue } from "../i18n";
import css from "./freedom.css?inline";
import * as Check from "./Check";
import * as GoalForm from "./GoalForm";
import * as Import from "./Import";
import * as Locked from "./Locked";
import * as Worth from "./Worth";

const PAGES: Record<string, unknown> = { Check, GoalForm, Import, Locked, Worth };
const catalogues = import.meta.glob("./locales/*.json", { import: "default" }) as Record<string, () => Promise<Catalogue>>;
let loaded = "";

export const page: Outside["page"] = (name) => PAGES[name] as ReturnType<Outside["page"]>;

export const words: Outside["words"] = async (language) => {
  if (!document.getElementById("own-styles")) {
    const style = document.createElement("style");
    style.id = "own-styles";
    style.textContent = css;
    document.head.append(style);
  }
  const load = catalogues[`./locales/${language}.json`];
  if (loaded === language || !load) return;
  try { addWords(await load()); loaded = language; } catch { /* in English then */ }
};
