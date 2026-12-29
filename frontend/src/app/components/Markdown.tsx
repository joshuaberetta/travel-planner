/* Longer texts: notes, messages and what the assistant writes, with the few
   marks people type anyway: **bold**, *italic*, lists, links, quotes, `code`,
   tables and headings (shown as a bold line). Everything is built as elements,
   never as HTML, so tags in a text stay text; a picture is never loaded, only
   linked. The text itself is stored as it was typed. */
import { Fragment, type ReactNode } from "react";

const MARKS = new RegExp([
  "`([^`\\n]{1,500})`",                                                  // 1 code
  "!?\\[([^\\[\\]\\n]{0,300})\\]\\(((?:[^()\\s]|\\([^()\\s]*\\)){1,1000})(?: \"[^\"\\n]*\")?\\)", // 2, 3 link or picture
  "<?(https?:\\/\\/[^\\s<>\"'`|]*[^\\s<>\"'`|.,;:!?)\\]*_])>?",           // 4 address
  "\\*\\*(\\S(?:[^\\n]{0,1000}?\\S)??)\\*\\*",                           // 5 bold
  "__(\\S(?:[^\\n]{0,1000}?\\S)??)__",                                   // 6 bold
  "\\*([^\\s*](?:[^\\n*]{0,1000}?[^\\s*])??)\\*",                         // 7 italic
  "_([^\\s_](?:[^\\n]{0,1000}?\\S)??)_",                                 // 8 italic
].join("|"), "gu");
const WORD = /[\p{L}\p{N}]/u;

const bare = (host: string) => host.replace(/^www\./, "").toLowerCase();

/** Where a link may go: the web, or a page of this app. Anything else (javascript:, data:, files) is no link. */
function target(href: string): URL | null {
  if (!/^(https?:\/\/|\/(?![/\\]))/i.test(href)) return null;
  try { return new URL(href, location.origin); } catch { return null; }
}

function Go({ href, children }: { href: string; children?: string }) {
  const url = target(href);
  if (!url) return <>{children ?? href}</>;
  const own = url.origin === location.origin;
  const path = url.pathname + url.search + url.hash;
  const text = children?.trim() || (own ? path : href.replace(/^https?:\/\//i, ""));
  // Words that look like one address and lead to another: say where they really go.
  const says = children && /^\s*(?:https?:\/\/)?((?:[\w-]+\.)+[a-z]{2,})(?=[/:?#\s]|$)/i.exec(children)?.[1];
  const shown = says && bare(says) !== bare(url.hostname) ? `${text} (${url.hostname})` : text;
  return own ? <a href={path}>{shown}</a> : <a href={url.href} target="_blank" rel="noopener noreferrer">{shown}</a>;
}

type Plain = (text: string) => ReactNode;

function inline(text: string, plain: Plain): ReactNode[] {
  const out: ReactNode[] = [];
  let from = 0;
  const marks = new RegExp(MARKS);
  for (let m = marks.exec(text); m; m = marks.exec(text)) {
    const end = m.index + m[0].length;
    const bold = m[5] ?? m[6];
    const italic = m[7] ?? m[8];
    // "2*3*4" and "snake_case_name" are not marks: those never touch a letter or digit outside.
    if ((bold ?? italic) !== undefined && (WORD.test(text[m.index - 1] ?? "") || WORD.test(text[end] ?? ""))) {
      marks.lastIndex = m.index + (bold !== undefined ? 2 : 1);
      continue;
    }
    if (m.index > from) out.push(<Fragment key={from}>{plain(text.slice(from, m.index))}</Fragment>);
    const key = `m${m.index}`;
    if (m[1] !== undefined) out.push(<code key={key}>{m[1]}</code>);
    else if (m[3] !== undefined) out.push(target(m[3]) ? <Go key={key} href={m[3]}>{m[2]}</Go> : <Fragment key={key}>{m[0]}</Fragment>);
    else if (m[4] !== undefined) out.push(<Go key={key} href={m[4]} />);
    else if (bold !== undefined) out.push(<strong key={key}>{inline(bold, plain)}</strong>);
    else out.push(<em key={key}>{inline(italic, plain)}</em>);
    from = end;
  }
  if (from < text.length) out.push(<Fragment key={from}>{plain(text.slice(from))}</Fragment>);
  return out;
}

// Up to two digits, so a line that starts with a year ("2027. ") stays a line.
const ITEM = /^(\s*)([-*•]|\d{1,2}[.)])\s+(\S.*)$/;
const RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const FENCE = /^\s*```/;
const HEAD = /^\s{0,3}#{1,6}\s+(\S.*?)\s*#*\s*$/;
const QUOTE = /^\s{0,3}>\s(.*)$/;

interface Item { text: string; number?: number; under: Item[] }

const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

function List({ items, plain, top }: { items: Item[]; plain: Plain; top?: boolean }) {
  const rows = items.map((item, i) => (
    <li key={i} value={item.number}>{inline(item.text, plain)}{item.under.length > 0 && <List items={item.under} plain={plain} />}</li>
  ));
  const dir = top ? "auto" : undefined;
  return items[0].number === undefined ? <ul dir={dir}>{rows}</ul> : <ol dir={dir}>{rows}</ol>;
}

function blocks(lines: string[], plain: Plain, deep = 0): ReactNode[] {
  const out: ReactNode[] = [];
  let para: string[] = [];
  const close = () => {
    if (para.length) out.push(<p key={out.length} dir="auto">{inline(para.join("\n"), plain)}</p>);
    para = [];
  };
  const add = (node: (key: number) => ReactNode) => { close(); out.push(node(out.length)); };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) { close(); continue; }
    if (FENCE.test(line)) {
      const end = lines.findIndex((l, n) => n > i && FENCE.test(l));
      if (end > 0) {
        const code = lines.slice(i + 1, end).join("\n");
        add((key) => <pre key={key}><code>{code}</code></pre>);
        i = end;
        continue;
      }
    }
    const head = HEAD.exec(line);
    if (head) { add((key) => <p key={key} dir="auto" className="md-head"><strong>{inline(head[1], plain)}</strong></p>); continue; }
    if (QUOTE.test(line) && deep < 3) {
      const said: string[] = [];
      for (; i < lines.length && /^\s{0,3}>/.test(lines[i]); i++) said.push(lines[i].replace(/^\s{0,3}>\s?/, ""));
      i--;
      add((key) => <blockquote key={key}>{blocks(said, plain, deep + 1)}</blockquote>);
      continue;
    }
    if (line.includes("|") && lines[i + 1]?.includes("|") && RULE.test(lines[i + 1])) {
      const heads = cells(line);
      const rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) rows.push(cells(lines[i]));
      i--;
      add((key) => (
        <div key={key} className="md-table" tabIndex={0}>
          <table dir="auto">
            <thead><tr>{heads.map((c, n) => <th key={n}>{inline(c, plain)}</th>)}</tr></thead>
            <tbody>{rows.map((row, r) => <tr key={r}>{heads.map((_, n) => <td key={n}>{inline(row[n] ?? "", plain)}</td>)}</tr>)}</tbody>
          </table>
        </div>
      ));
      continue;
    }
    if (ITEM.test(line)) {
      const items: Item[] = [];
      const base = ITEM.exec(line)![1].length;
      const numbered = /\d/.test(ITEM.exec(line)![2]);
      for (; i < lines.length; i++) {
        const m = ITEM.exec(lines[i]);
        const last = items[items.length - 1];
        if (m) {
          const number = /\d/.test(m[2]) ? parseInt(m[2], 10) : undefined;
          const row = { text: m[3], number, under: [] };
          if (last && m[1].length >= base + 2) last.under.push(row);
          else if ((number !== undefined) === numbered) items.push(row);
          else break;
        } else if (!lines[i].trim()) {
          // An empty line between two items doesn't end the list.
          const next = ITEM.exec(lines[i + 1] ?? "");
          if (!next || (next[1].length < base + 2 && /\d/.test(next[2]) !== numbered)) break;
        } else if (/^\s{2,}/.test(lines[i]) && last) {
          const at = last.under[last.under.length - 1] ?? last;
          at.text += `\n${lines[i].trim()}`;
        } else break;
      }
      i--;
      add((key) => <Fragment key={key}><List items={items} plain={plain} top /></Fragment>);
      continue;
    }
    para.push(line);
  }
  close();
  return out;
}

/** `plain` shows the words between the marks, for a text with something of its own in it, such as names. */
export function Markdown({ text, className = "", plain = (words) => words }: { text: string; className?: string; plain?: Plain }) {
  if (!text?.trim()) return null;
  return <div className={`md ${className}`.trim()}>{blocks(text.replace(/\r\n?/g, "\n").split("\n"), plain)}</div>;
}
