/* A small drawing for each kind of event: line art, no pictures. */
import type { ReactNode } from "react";

const MARKS: Record<string, ReactNode> = {
  meetup: <><circle cx="8" cy="9" r="2.6" /><circle cx="16" cy="9" r="2.6" /><path d="M3.500 19c.400-3 2.200-4.600 4.500-4.600 1.700 0 3.100.800 4 2.300.900-1.500 2.300-2.300 4-2.300 2.300 0 4.100 1.600 4.500 4.600" /></>,
  music: <><path d="M9 17.500V6l10-2v11.500" /><circle cx="6.500" cy="17.500" r="2.500" /><circle cx="16.500" cy="15.500" r="2.500" /></>,
  festival: <><path d="M12 3v18M12 4l7 3-7 3" /><path d="M4 21c1-6 4-9 8-9s7 3 8 9" /><path d="M8.500 21c.500-3.500 1.700-6 3.500-9M15.500 21c-.500-3.500-1.700-6-3.500-9" /></>,
  food: <><path d="M6 3v7a2 2 0 0 0 4 0V3M8 3v18" /><path d="M16 21V3c2.500 1.500 3.500 4 3.500 7 0 2-1 3-3.500 3" /></>,
  arts: <><rect x="4" y="5" width="16" height="12" rx="0.500" /><path d="M4 14l4.500-4 4 3.500 3-2.500 4.500 4" /><circle cx="15.500" cy="8.800" r="1.200" /><path d="M9 21l3-4 3 4" /></>,
  sport: <><circle cx="12" cy="12" r="8.500" /><path d="M12 7.500l4.300 3.100-1.600 5H9.300l-1.600-5zM12 3.500v4M20 10.500l-3.700.100M17 19l-2.300-3.400M7 19l2.300-3.400M4 10.500l3.700.100" /></>,
  market: <><path d="M4 10l1.500-5h13L20 10" /><path d="M4 10a2 2 0 0 0 4 0 2 2 0 0 0 4 0 2 2 0 0 0 4 0 2 2 0 0 0 4 0" /><path d="M5.500 12.500V20h13v-7.500M10 20v-4.500h4V20" /></>,
  outdoors: <><path d="M2.500 19l6.500-11 4 6.500 2.500-3.500 6 8z" /><circle cx="17.500" cy="6" r="2" /></>,
  nightlife: <><path d="M5 5h14l-7 8zM12 13v7M8 20h8" /><path d="M15 8l3-4" /></>,
  talks: <><path d="M4 5h16v10h-8l-4 4v-4H4z" /><path d="M8 9h8M8 12h5" /></>,
  family: <><circle cx="7.500" cy="6.500" r="2.300" /><circle cx="17" cy="9" r="1.800" /><path d="M4 20v-5.500c0-2 1.500-3.500 3.500-3.500s3.500 1.500 3.500 3.500V20M14 20v-4c0-1.700 1.300-3 3-3s3 1.300 3 3v4" /></>,
  other: <><path d="M12 3.500l2.500 5.300 5.800.700-4.300 4 1.100 5.700L12 16.400 6.900 19.200 8 13.500l-4.300-4 5.800-.700z" /></>,
};

export function KindMark({ kind, className = "" }: { kind: string; className?: string }) {
  return (
    <svg className={`kind-mark ${className}`.trim()} viewBox="0 0 24 24" aria-hidden="true">
      {MARKS[kind] ?? MARKS.other}
    </svg>
  );
}
