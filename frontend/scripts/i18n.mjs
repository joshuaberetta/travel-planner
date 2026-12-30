// Keeps the translations in step with the text in the code.
//
//   npm run i18n           add new text to every catalogue (empty, to fill in)
//                          and drop text the code no longer uses
//   npm run i18n -- --check  fail if any text is missing, stale or malformed
//
// The app, the homepage and a part with a script of its own have a catalogue
// each, so none loads another's.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const src = fileURLToPath(new URL("../src/", import.meta.url));
const LANGUAGES = ["fr", "es", "ar"];
const CATALOGUES = [
  { name: "app", from: ["app", "i18n"], to: "i18n/locales" },
  { name: "homepage", from: ["site"], to: "i18n/site" },
  { name: "freedom", from: ["freedom"], to: "freedom/locales" },
].filter((c) => c.from.every((d) => fs.existsSync(path.join(src, d))));

const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? walk(path.join(dir, e.name)) : /\.tsx?$/.test(e.name) && !/\.test\./.test(e.name) ? [path.join(dir, e.name)] : []);

/** Every text in a file: one entry a text, or {one, other} for text that counts. */
function texts(file) {
  const tree = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found = [];
  const literal = (n) => {
    if (n && ts.isJsxExpression(n)) n = n.expression;
    return n && (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) ? n.text : undefined;
  };
  const visit = (n) => {
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression)) {
      const [a, b] = n.arguments.map(literal);
      if (["t", "msg"].includes(n.expression.text)) {
        // t(cond ? "a" : "b") is found through its parts
        if (a !== undefined) found.push({ other: a });
      } else if (n.expression.text === "tn" && b !== undefined) found.push({ one: a, other: b });
    }
    if ((ts.isJsxSelfClosingElement(n) || ts.isJsxOpeningElement(n)) && n.tagName.getText() === "T") {
      const prop = (name) => literal(n.attributes.properties.find((p) => p.name?.getText() === name)?.initializer);
      if (prop("text") !== undefined) found.push({ one: prop("one"), other: prop("text") });
    }
    ts.forEachChild(n, visit);
  };
  visit(tree);
  return found;
}

const marks = (s) => [...new Set(s.match(/\{\w+\}|<\/?\w+>/g) ?? [])].sort().join(" ");
const check = process.argv.includes("--check");
const problems = [];

for (const { name, from, to } of CATALOGUES) {
  const wanted = new Map();
  for (const file of from.flatMap((d) => walk(path.join(src, d)))) {
    for (const x of texts(file)) if (!wanted.get(x.other)?.one) wanted.set(x.other, x);
  }
  for (const language of LANGUAGES) {
    const file = path.join(src, to, `${language}.json`);
    const old = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : {};
    const forms = new Intl.PluralRules(language).resolvedOptions().pluralCategories;
    const say = (what, key) => problems.push(`${name} ${language}: ${what}: ${JSON.stringify(key)}`);
    const next = {};
    for (const [key, x] of [...wanted].sort(([a], [b]) => (a < b ? -1 : 1))) {
      const has = old[key];
      if (x.one === undefined) {
        next[key] = typeof has === "string" ? has : "";
        if (!next[key]) say("not translated", key);
        else if (marks(next[key]) !== marks(key)) say("{values} or <tags> differ", key);
      } else {
        next[key] = Object.fromEntries(forms.map((f) => [f, has?.[f] ?? ""]));
        if (Object.values(next[key]).some((v) => !v)) say("a plural form is missing", key);
        // {n} may be spelled out ("one night"), but nothing else may go missing.
        const bare = (s) => marks(s.replaceAll("{n}", ""));
        if (Object.values(next[key]).some((v) => v && bare(v) !== bare(key))) say("{values} or <tags> differ", key);
      }
    }
    for (const key of Object.keys(old)) if (!wanted.has(key)) say("no longer used", key);
    if (!check) {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, JSON.stringify(next, null, 1) + "\n");
    }
  }
  console.log(`${name}: ${wanted.size} texts`);
}

if (problems.length) {
  console.log(problems.slice(0, 40).join("\n") + (problems.length > 40 ? `\n… and ${problems.length - 40} more` : ""));
  if (check) process.exit(1);
}
