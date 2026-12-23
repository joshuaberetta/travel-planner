/* A picture to post: someone's map of the world with a few numbers, drawn on a canvas
   in the paper look. Made in the browser from what is already on the page; nothing is
   sent anywhere until the person shares or saves it themselves. */
import { HEIGHT, WIDTH, project, type LngLat, type World } from "./world";

export interface CardSpec {
  /** A short line above the title, in capitals: "WHERE I'VE BEEN". */
  kicker: string;
  title: string;
  /** Up to three figures under the map: [figure, what it counts]. */
  numbers: [string, string][];
  /** Countries to fill in, by code, each with its colour. */
  fills: Record<string, string>;
  /** Places with no outline of their own, as [lng, lat]. */
  offMap?: Record<string, LngLat>;
  pins?: { lng: number; lat: number }[];
  /** Join the pins in order with a dashed line and number them: a route. */
  route?: boolean;
  legend?: [string, string][];
  /** Names to list under the figures, as many as fit. */
  items: string[];
  /** Says how many names didn't fit: "and 12 more". */
  more: (n: number) => string;
  /** The address at the foot. */
  site: string;
  rtl?: boolean;
}

export const SIZES = { story: [1080, 1920], square: [1080, 1080] } as const;
export type Size = keyof typeof SIZES;

export const INK = { paper: "#f3eee1", card: "#faf6ec", sea: "#ebe4d2", land: "#fbf8ef", ink: "#1f1b16", text: "#3a342b", muted: "#665d4e", line: "#b9ad92", accent: "#a3311f", been: "#cfa544", lived: "#a3311f", theirs: "#4f7f86", both: "#7a4766" };

const TYPE = '"Courier Prime", "Courier New", monospace';
const SANS = '"IBM Plex Sans", system-ui, sans-serif';

/** Where the map sits in its frame: scaled up to what is filled in, never past the world's edges. */
export function mapView(points: [number, number][], width: number, maxHeight: number, close = false) {
  const pad = close ? 50 : 140;  // a route is looked at from nearer than a lifetime of countries
  const whole = width / WIDTH;
  let scale = whole, cx = WIDTH / 2, cy = HEIGHT / 2;
  if (points.length) {
    const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
    const w = Math.max(...xs) - Math.min(...xs) + pad, h = Math.max(...ys) - Math.min(...ys) + pad;
    scale = Math.min(Math.max(Math.min(width / w, maxHeight / h), whole), whole * (close ? 14 : 5));
    cx = (Math.max(...xs) + Math.min(...xs)) / 2;
    cy = (Math.max(...ys) + Math.min(...ys)) / 2;
  }
  const height = Math.min(maxHeight, HEIGHT * scale);
  const x = Math.min(0, Math.max(width - WIDTH * scale, width / 2 - cx * scale));
  const y = Math.min(0, Math.max(height - HEIGHT * scale, height / 2 - cy * scale));
  return { scale, x, y, height };
}

/** Names on lines no wider than `width`, joined by dots; what doesn't fit in `lines` is counted at the end. */
export function fitList(items: string[], lines: number, width: number, measure: (s: string) => number, more: (n: number) => string): string[] {
  const out: string[] = [];
  let i = 0;
  while (i < items.length && out.length < lines) {
    let line = "";
    const last = out.length === lines - 1;
    while (i < items.length) {
      const next = line ? `${line} · ${items[i]}` : items[i];
      const left = items.length - i - 1;
      // On the last line, keep room to say how many are left over.
      const tail = last && left > 0 ? ` · ${more(left)}` : "";
      if (measure(next + tail) > width && line) break;
      line = next;
      i++;
    }
    out.push(line);
  }
  if (i < items.length && out.length) out[out.length - 1] += ` · ${more(items.length - i)}`;
  return out;
}

function wrap(ctx: CanvasRenderingContext2D, text: string, width: number, max: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (ctx.measureText(next).width > width && line) { lines.push(line); line = word; } else line = next;
  }
  if (line) lines.push(line);
  if (lines.length > max) { lines.length = max; lines[max - 1] = lines[max - 1].replace(/.{2}$/, "…"); }
  return lines;
}

function round(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

export function drawCard(ctx: CanvasRenderingContext2D, spec: CardSpec, size: Size, world: World, grain?: CanvasImageSource) {
  const [W, H] = SIZES[size];
  const story = size === "story";
  const pad = 84, inner = W - 2 * pad;
  const type = spec.rtl ? SANS : TYPE;  // the typewriter face has no Arabic
  ctx.direction = spec.rtl ? "rtl" : "ltr";
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";

  // Drawn twice: once to see how far down it reaches, then again in the middle of the page.
  const foot = H - (story ? 150 : 104);
  const paper = () => {
  ctx.fillStyle = INK.paper;
  ctx.fillRect(0, 0, W, H);
  if (grain) {
    const pattern = ctx.createPattern(grain, "repeat");
    if (pattern) { ctx.fillStyle = pattern; ctx.fillRect(0, 0, W, H); }
  }
  ctx.strokeStyle = INK.ink;
  ctx.lineWidth = 4;
  round(ctx, 36, 36, W - 72, H - 72, 28);
  ctx.stroke();
  };

  const content = () => {
  // The kicker, as a stamp; then the title.
  let y = story ? 170 : 126;
  ctx.font = `700 ${story ? 34 : 30}px ${type}`;
  if (!spec.rtl) ctx.letterSpacing = "5px";
  const kicker = spec.rtl ? spec.kicker : spec.kicker.toUpperCase();
  const kw = ctx.measureText(kicker).width + 44;
  ctx.strokeStyle = INK.accent;
  ctx.lineWidth = 3;
  round(ctx, W / 2 - kw / 2, y - 42, kw, 60, 8);
  ctx.stroke();
  ctx.fillStyle = INK.accent;
  ctx.fillText(kicker, W / 2 + (spec.rtl ? 0 : 2), y);
  ctx.letterSpacing = "0px";

  const big = story ? 84 : 68;
  ctx.font = `700 ${big}px ${type}`;
  ctx.fillStyle = INK.ink;
  y += story ? 128 : 100;
  for (const line of wrap(ctx, spec.title, inner, 2)) { ctx.fillText(line, W / 2, y); y += big * 1.12; }
  y += story ? 8 : -14;

  // The map.
  const points: [number, number][] = [];
  for (const code of Object.keys(spec.fills)) {
    const spot = world.spots.get(code);
    if (spot) points.push([spot.x, spot.y]);
    else if (spec.offMap?.[code]) points.push(project(spec.offMap[code]));
  }
  const pins = (spec.pins ?? []).map((p) => project([p.lng, p.lat]));
  points.push(...pins);
  const view = mapView(points, inner, story ? 700 : spec.legend?.length ? 330 : 390, spec.route);
  ctx.save();
  round(ctx, pad, y, inner, view.height, 14);
  ctx.fillStyle = INK.sea;
  ctx.fill();
  ctx.clip();
  ctx.translate(pad + view.x, y + view.y);
  ctx.scale(view.scale, view.scale);
  const k = 1 / view.scale;
  ctx.fillStyle = INK.land;
  ctx.fill(new Path2D(world.land));
  for (const [code, colour] of Object.entries(spec.fills)) {
    const d = world.countries.get(code);
    if (d) { ctx.fillStyle = colour; ctx.fill(new Path2D(d)); }
  }
  ctx.strokeStyle = INK.line;
  ctx.lineWidth = 1.1 * k;
  ctx.setLineDash([4 * k, 4 * k]);
  ctx.stroke(new Path2D(world.borders));
  ctx.setLineDash([]);
  ctx.strokeStyle = INK.ink;
  ctx.lineWidth = 2.2 * k;
  ctx.lineJoin = "round";
  ctx.stroke(new Path2D(world.land));
  // Countries too small to see, and places with no outline: a dot.
  for (const [code, colour] of Object.entries(spec.fills)) {
    const spot = world.spots.get(code);
    const at = spot ? (spot.area * view.scale * view.scale < 120 ? [spot.x, spot.y] : null) : spec.offMap?.[code] ? project(spec.offMap[code]) : null;
    if (!at) continue;
    ctx.beginPath();
    ctx.arc(at[0], at[1], 7 * k, 0, 2 * Math.PI);
    ctx.fillStyle = colour;
    ctx.fill();
    ctx.lineWidth = 2 * k;
    ctx.stroke();
  }
  if (spec.route && pins.length > 1) {
    ctx.beginPath();
    pins.forEach(([x, yy], i) => (i ? ctx.lineTo(x, yy) : ctx.moveTo(x, yy)));
    ctx.strokeStyle = INK.ink;
    ctx.lineWidth = 3.5 * k;
    ctx.setLineDash([3 * k, 9 * k]);
    ctx.lineCap = "round";
    ctx.stroke();
    ctx.setLineDash([]);
  }
  const r = (spec.route ? 19 : 11) * k;
  pins.forEach(([x, yy], i) => {
    ctx.beginPath();
    ctx.arc(x, yy, r, 0, 2 * Math.PI);
    ctx.fillStyle = INK.accent;
    ctx.fill();
    ctx.strokeStyle = INK.card;
    ctx.lineWidth = 3 * k;
    ctx.stroke();
    if (spec.route) {
      ctx.font = `700 ${22 * k}px ${SANS}`;
      ctx.fillStyle = INK.card;
      ctx.textBaseline = "middle";
      ctx.fillText(String(i + 1), x, yy + 1.5 * k);
      ctx.textBaseline = "alphabetic";
    }
  });
  ctx.restore();
  ctx.strokeStyle = INK.ink;
  ctx.lineWidth = 4;
  round(ctx, pad, y, inner, view.height, 14);
  ctx.stroke();
  y += view.height;

  // What the colours mean.
  if (spec.legend?.length) {
    y += 52;
    ctx.font = `500 28px ${SANS}`;
    const widths = spec.legend.map(([, label]) => ctx.measureText(label).width + 40);
    const total = widths.reduce((a, b) => a + b, 0) + 44 * (spec.legend.length - 1);
    let x = spec.rtl ? W / 2 + total / 2 : W / 2 - total / 2;
    ctx.textAlign = "start";
    spec.legend.forEach(([colour, label], i) => {
      const box = spec.rtl ? x - 26 : x;
      ctx.fillStyle = colour;
      ctx.fillRect(box, y - 23, 26, 26);
      ctx.strokeStyle = INK.ink;
      ctx.lineWidth = 2.5;
      ctx.strokeRect(box, y - 23, 26, 26);
      ctx.fillStyle = INK.text;
      ctx.fillText(label, spec.rtl ? x - 40 : x + 40, y);
      x += (spec.rtl ? -1 : 1) * (widths[i] + 44);
    });
    ctx.textAlign = "center";
  }

  // The figures, side by side.
  const n = spec.numbers.length;
  const tall = story ? 104 : 80;
  y += story ? 150 : 108;
  spec.numbers.forEach(([figure, label], i) => {
    const at = spec.rtl ? n - 1 - i : i;
    const x = pad + (inner * (at + 0.5)) / n;
    let px = tall;
    do ctx.font = `700 ${px}px ${TYPE}`; while (ctx.measureText(figure).width > inner / n - 24 && (px -= 4) > 30);
    ctx.fillStyle = INK.ink;
    ctx.fillText(figure, x, y);
    ctx.font = `500 ${story ? 30 : 26}px ${SANS}`;
    ctx.fillStyle = INK.muted;
    ctx.fillText(label, x, y + (story ? 48 : 40));
  });
  y += story ? 48 : 40;

  // The names, as many lines as there is room for.
  const px = story ? 32 : 27, lead = px * 1.5;
  const room = Math.floor((foot - 70 - y - 50) / lead);
  if (room >= 1 && spec.items.length) {
    ctx.strokeStyle = INK.line;
    ctx.lineWidth = 2;
    ctx.setLineDash([8, 8]);
    ctx.beginPath();
    ctx.moveTo(pad, y + 44);
    ctx.lineTo(W - pad, y + 44);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = `400 ${px}px ${SANS}`;
    ctx.fillStyle = INK.text;
    const lines = fitList(spec.items, Math.min(room, story ? 9 : 3), inner, (s) => ctx.measureText(s).width, spec.more);
    let ly = y + 44 + lead + 12;
    for (const line of lines) { ctx.fillText(line, W / 2, ly); ly += lead; }
    y = ly - lead;
  }
  return y;
  };

  paper();
  const slack = foot - 90 - content();
  paper();
  ctx.save();
  ctx.translate(0, Math.max(0, slack / 2 - (story ? 20 : 0)));
  content();
  ctx.restore();

  // The mark and the address.
  ctx.direction = "ltr";
  ctx.font = `700 ${story ? 44 : 38}px ${TYPE}`;
  const name = "Vagemo";
  const mark = story ? 56 : 48, gap = 18;
  const nw = ctx.measureText(name).width;
  ctx.font = `400 ${story ? 30 : 26}px ${SANS}`;
  const sw = ctx.measureText(spec.site).width;
  const total = mark + gap + nw + 28 + sw;
  let x = W / 2 - total / 2;
  logo(ctx, x, foot - mark + 8, mark);
  x += mark + gap;
  ctx.textAlign = "left";
  ctx.font = `700 ${story ? 44 : 38}px ${TYPE}`;
  ctx.fillStyle = INK.ink;
  ctx.fillText(name, x, foot);
  ctx.font = `400 ${story ? 30 : 26}px ${SANS}`;
  ctx.fillStyle = INK.muted;
  ctx.fillText(spec.site, x + nw + 28, foot);
}

/** The mark, as in logo.tsx, `size` across. */
function logo(ctx: CanvasRenderingContext2D, x: number, y: number, size: number) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(size / 64, size / 64);
  ctx.strokeStyle = INK.ink;
  ctx.fillStyle = INK.ink;
  ctx.lineWidth = 4;
  round(ctx, 3, 3, 58, 58, 12);
  ctx.stroke();
  ctx.lineCap = "round";
  ctx.setLineDash([1, 8]);
  ctx.stroke(new Path2D("M17 46C19 26 34 17 47 21"));
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.arc(17, 46, 5, 0, 2 * Math.PI);
  ctx.fill();
  ctx.fillStyle = INK.accent;
  ctx.beginPath();
  ctx.arc(47, 21, 5.5, 0, 2 * Math.PI);
  ctx.fill();
  ctx.restore();
}
