/** The mark: a route from one place to the next, drawn in ink, as in static/img/icon.svg.
    It takes the colour of the text beside it; the place you are going is in the red ink. */
export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 64 64" aria-hidden="true">
      <rect x="3" y="3" width="58" height="58" rx="12" fill="none" stroke="currentColor" strokeWidth="4" />
      <path d="M17 46C19 26 34 17 47 21" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" strokeDasharray="1 8" />
      <circle cx="17" cy="46" r="5" fill="currentColor" />
      <circle cx="47" cy="21" r="5.5" fill="var(--accent, #a3311f)" />
    </svg>
  );
}
