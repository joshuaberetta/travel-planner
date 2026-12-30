/* Pins that would cover each other are drawn as one with a number, and come
   apart as the map is zoomed in. Pins on the very same spot never do, so
   those can be fanned out around it. */

export interface Dot { key: string; r: number; sx: number; sy: number }

/** Which dots go together: each takes in the later ones it touches or nearly does. Depends on
    the distances only, so nothing changes while the map is dragged. */
export function together<D extends Dot>(dots: D[]): D[][] {
  const groups: D[][] = [];
  const taken = new Set<string>();
  dots.forEach((d, i) => {
    if (taken.has(d.key)) return;
    const near = dots.slice(i + 1).filter((o) => !taken.has(o.key) && Math.hypot(o.sx - d.sx, o.sy - d.sy) < d.r + o.r + 5);
    near.forEach((o) => taken.add(o.key));
    groups.push([d, ...near]);
  });
  return groups;
}

/** The same with where each group is drawn: a number sits in the middle of its pins and is
    larger than they are, so it can reach a pin none of them did. Until nothing touches. */
export function settled<D extends Dot>(dots: D[], number: number): D[][] {
  let groups = dots.map((d) => [d]);
  for (;;) {
    const drawn = groups.map((these, i) => {
      const [sx, sy] = middle(these);
      return { key: String(i), r: these.length > 1 ? number : these[0].r, sx, sy };
    });
    const next = together(drawn).map((these) => these.flatMap((d) => groups[Number(d.key)]));
    if (next.length === groups.length) return next;
    groups = next;
  }
}

/** How far around each dot a tap still counts: up to `most`, and never onto another dot. */
export function reach(dots: Dot[], most: (d: Dot) => number): number[] {
  return dots.map((d) => dots.reduce((far, o) => o === d ? far : Math.min(far, Math.max(d.r, Math.hypot(o.sx - d.sx, o.sy - d.sy) - o.r)), most(d)));
}

export function middle(dots: { sx: number; sy: number }[]): [number, number] {
  return [dots.reduce((sum, d) => sum + d.sx, 0) / dots.length, dots.reduce((sum, d) => sum + d.sy, 0) / dots.length];
}

/** Where the `i`th of `n` fanned-out pins goes, from the spot they share. */
export function fan(i: number, n: number): [number, number] {
  const far = Math.max(34, (n * 30) / (2 * Math.PI)), turn = (i / n) * 2 * Math.PI - Math.PI / 2;
  return [Math.cos(turn) * far, Math.sin(turn) * far];
}
