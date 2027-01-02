/* The app's icons: 24px line drawings, coloured by the text around them. */
const PATHS: Record<string, React.ReactNode> = {
  home: <path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z" />,
  check: <path d="M4 6.5l1.5 1.5L8 5M4 13.5l1.5 1.5L8 12M12 7h8M12 14h8M12 20h8M5 20h1" />,
  timeline: <><path d="M3 6h9M8 12h11M5 18h9" /><path d="M16 6h5M3 12h1M18 18h3" opacity=".45" /></>,
  case: <path d="M5 8h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1zM9 8V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3M9 12v4M15 12v4" />,
  overlap: <><circle cx="9" cy="12" r="6" /><circle cx="15" cy="12" r="6" /></>,
  wallet: <path d="M18 8V5a1 1 0 0 0-1-1H6a2 2 0 0 0 0 4h13a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H6a2 2 0 0 1-2-2V6M16 14h.01" />,
  people: <><circle cx="9" cy="8" r="3.5" /><path d="M3 20c0-3.5 2.5-6 6-6s6 2.5 6 6M16 4.8a3.5 3.5 0 0 1 0 6.4M18 14.5c2 .9 3 2.9 3 5.5" /></>,
  branch: <><circle cx="6" cy="5" r="2" /><circle cx="6" cy="19" r="2" /><circle cx="18" cy="9" r="2" /><path d="M6 7v10M18 11c0 4-12 2-12 6" /></>,
  inbox: <path d="M4 13l2.5-8h11L20 13v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1zM4 13h5a3 3 0 0 0 6 0h5" />,
  shield: <path d="M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z" />,
  out: <path d="M14 4H6a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h8M10 12h11M17 8l4 4-4 4" />,
  share: <path d="M12 15V4M8 7.5L12 3.5l4 4M6 11v8a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-8" />,
  plus: <path d="M12 5v14M5 12h14" />,
  minus: <path d="M5 12h14" />,
  page: <><path d="M7 3h7l4 4v14H7z" /><path d="M14 3v4h4M10 12h5M10 16h5" /></>,
  moon: <path d="M20 14.5A8.500 8.500 0 0 1 9.500 4 8.500 8.500 0 1 0 20 14.500z" />,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 3v1.500M12 19.500V21M3 12h1.500M19.500 12H21M5.600 5.600l1.100 1.100M17.300 17.300l1.100 1.100M5.600 18.400l1.100-1.100M17.300 6.700l1.100-1.100" /></>,
  pack: <><path d="M7 20h10a1.500 1.500 0 0 0 1.500-1.500V11a6.500 6.500 0 0 0-13 0v7.500A1.500 1.500 0 0 0 7 20zM9.500 5V4a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v1" /><path d="M8.500 20v-5h7v5M10 10h4" /></>,
  tick: <path d="M5 12.500l4.500 4.500L19 7.500" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  mic: <><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3" /></>,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  panel: <path d="M5 4h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM9.500 4v16" />,
  filter: <path d="M4 6h16M7 12h10M10 18h4" />,
  fit: <path d="M4 9V5a1 1 0 0 1 1-1h4M15 4h4a1 1 0 0 1 1 1v4M20 15v4a1 1 0 0 1-1 1h-4M9 20H5a1 1 0 0 1-1-1v-4" />,
  lines: <><path d="M3 7h6l4 5h8M3 17h6l4-5" /><circle cx="13" cy="12" r="1.600" /></>,
  info: <><circle cx="12" cy="12" r="8.500" /><path d="M12 11v5M12 8v.01" /></>,
  globe: <><circle cx="12" cy="12" r="8.500" /><path d="M3.500 12h17M12 3.500c2.500 2.300 3.700 5.200 3.700 8.500s-1.200 6.200-3.700 8.500c-2.500-2.300-3.700-5.200-3.700-8.500S9.500 5.800 12 3.500z" /></>,
  list: <path d="M8 7h12M8 12h12M8 17h12M4 7h.01M4 12h.01M4 17h.01" />,
  chat: <path d="M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-7l-4.500 3.500V16H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z" />,
  split: <path d="M4 12h5l4-6h7M9 12l4 6h7M17 3.500L20 6l-3 2.500M17 15.500L20 18l-3 2.500" />,
  chevron: <path d="M9 6l6 6-6 6" />,
  up: <path d="M12 19V5M6 11l6-6 6 6" />,
  ticket: <><path d="M4 7h16v3.500a1.500 1.500 0 0 0 0 3V17H4v-3.500a1.500 1.500 0 0 0 0-3z" /><path d="M14.500 7v2M14.500 11v2M14.500 15v2" /></>,
  edit: <path d="M4 20h4L19 9l-4-4L4 16zM13.500 6.500l4 4" />,
  trash: <path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10 11v5M14 11v5" />,
  pin: <><path d="M12 21s-6.500-5.800-6.500-11a6.500 6.500 0 0 1 13 0c0 5.200-6.500 11-6.500 11z" /><circle cx="12" cy="10" r="2.300" /></>,
  calendar: <path d="M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zM4 10.500h16M8 3.500v4M16 3.500v4" />,
  booked: <path d="M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zM4 10.500h16M8 3.500v4M16 3.500v4M9 15.200l2 2 4-4" />,
  compass: <><circle cx="12" cy="12" r="8.500" /><path d="M15.500 8.500l-2 5-5 2 2-5z" /></>,
  star: <path d="M12 4l2.400 5 5.400.700-4 3.800 1 5.400L12 16.300 7.200 18.900l1-5.400-4-3.800 5.400-.700z" />,
  play: <path d="M8 5.500v13l10.500-6.500z" />,
  pause: <path d="M8 5v14M16 5v14" />,
  clip: <path d="M8 12.5l5.500-5.500a2.500 2.500 0 0 1 3.500 3.500l-7 7a4 4 0 0 1-5.700-5.700l7-7" />,
  camera: <><path d="M4 8h4l1.500-2.500h5L16 8h4v11H4z" /><circle cx="12" cy="13" r="3.200" /></>,
  download: <path d="M12 4v11M8 11.500l4 4 4-4M5 20h14" />,
};

/** Drawings that point along the line of text: mirrored where it runs right to left. */
const TURNS = new Set(["chevron", "out", "panel", "list", "chat"]);

export function Icon({ name, className = "" }: { name: string; className?: string }) {
  return (
    <svg className={`icon${TURNS.has(name) ? " turns" : ""} ${className}`.trim()} viewBox="0 0 24 24" aria-hidden="true">
      {PATHS[name] ?? PATHS.chevron}
    </svg>
  );
}
