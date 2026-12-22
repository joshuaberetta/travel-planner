/* What the homepage tells browsers, search engines and link previews, in its
   language. scripts/build-site.mjs writes these into each page's <head>. */
import { t } from "../i18n";

export { LANGUAGES, setLanguage } from "../i18n";

export const head = () => ({
  title: t("Vagemo: the AI travel planner that does the legwork"),
  description: t("Plan your year on a timeline and a map, alone or with friends. Vagemo looks up entry rules, checks your documents, sorts your bookings and tells you what to do before you go."),
  imageAlt: t("A world map with three people's trips for the year, and the words: the travel planner that does the legwork"),
});
