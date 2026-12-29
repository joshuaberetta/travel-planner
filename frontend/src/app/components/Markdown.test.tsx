import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { Markdown } from "./Markdown";

afterEach(cleanup);
const html = (text: string) => render(<Markdown text={text} />).container.querySelector(".md")?.innerHTML ?? "";
const show = (text: string) => render(<Markdown text={text} />).container;

test("what people type every day stays as it is", () => {
  for (const text of ["#3 bus", "2*3*4", "snake_case_name", "5 - 7 May", "~20 EUR", "2027. A good year", "a * b * c", "* ", "**", "5 > 3", ">3 people", "C:\\_x_y", "[1] and (2)", "**Ana", "x_1 and y_2"]) {
    expect(html(text), text).toBe(`<p dir="auto">${text.replace(/>/g, "&gt;")}</p>`);
  }
});

test("marks become elements", () => {
  expect(html("**Bold** and *thin* and _thin_, `code`")).toBe('<p dir="auto"><strong>Bold</strong> and <em>thin</em> and <em>thin</em>, <code>code</code></p>');
  expect(html("**a *b* c**")).toBe('<p dir="auto"><strong>a <em>b</em> c</strong></p>');
  expect(html("**one** two **three**")).toBe('<p dir="auto"><strong>one</strong> two <strong>three</strong></p>');
  expect(html("## Before you go")).toBe('<p dir="auto" class="md-head"><strong>Before you go</strong></p>');
  expect(html("One\ntwo\n\nthree")).toBe('<p dir="auto">One\ntwo</p><p dir="auto">three</p>');
  expect(html("> said\n> so")).toBe('<blockquote><p dir="auto">said\nso</p></blockquote>');
});

test("lists, with one inside another, and numbers as typed", () => {
  expect(html("To do:\n- one\n  - under\n- two")).toBe('<p dir="auto">To do:</p><ul dir="auto"><li>one<ul><li>under</li></ul></li><li>two</li></ul>');
  expect(html("7. seven\n\n9. nine")).toBe('<ol dir="auto"><li value="7">seven</li><li value="9">nine</li></ol>');
  expect(html("- a\n1. b")).toBe('<ul dir="auto"><li>a</li></ul><ol dir="auto"><li value="1">b</li></ol>');
});

test("a table scrolls by itself and fills missing cells", () => {
  const table = show("| A | B |\n|---|---|\n| 1 | 2 |\n| 3 |").querySelector(".md-table table")!;
  expect(table.querySelectorAll("th")).toHaveLength(2);
  expect(table.querySelectorAll("td")).toHaveLength(4);
});

test("HTML is shown, never run, and pictures are only linked", () => {
  const box = show("<img src=x onerror=alert(1)> <script>alert(1)</script> ![map](https://example.org/a.png)");
  expect(box.querySelector("img, script")).toBeNull();
  expect(box.textContent).toContain("<script>alert(1)</script>");
  expect(box.querySelector("a")!.getAttribute("href")).toBe("https://example.org/a.png");
});

test("links go to the web or to a page of the app, and nowhere else", () => {
  for (const bad of ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "//evil.example", "/\\evil.example", "file:///etc", "vbscript:x"]) {
    expect(show(`[here](${bad})`).querySelector("a"), bad).toBeNull();
  }
  const out = show("See https://example.org/a_b_c?q=1. Or [the page](https://example.org/x_(y)).").querySelectorAll("a");
  expect([...out].map((a) => [a.textContent, a.getAttribute("href"), a.rel])).toEqual([
    ["example.org/a_b_c?q=1", "https://example.org/a_b_c?q=1", "noopener noreferrer"],
    ["the page", "https://example.org/x_(y)", "noopener noreferrer"],
  ]);
  const own = show(`[Porto](/stays/ab/) ${location.origin}/stays/cd/`).querySelectorAll("a");
  expect([...own].map((a) => [a.textContent, a.getAttribute("href"), a.target])).toEqual([["Porto", "/stays/ab/", ""], ["/stays/cd/", "/stays/cd/", ""]]);
});

test("a link that names another address says where it goes", () => {
  expect(show("[bank.example](https://evil.example/)").textContent).toBe("bank.example (evil.example)");
  expect(show("[www.bank.example/login](https://bank.example/login)").textContent).toBe("www.bank.example/login");
});

test("a long run of marks doesn't hang", () => {
  const start = performance.now();
  for (const bit of ["*", "**a", "_a", "[", "`", "- ", "> ", "[a](", "|-"]) show(bit.repeat(4000));
  expect(performance.now() - start).toBeLessThan(3000);
});
