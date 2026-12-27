/* MindMeet AI özgün M-ses dalgası işareti (tek çizgide iki tepe, mavi-mor geçiş) */
export function BrandMark({ compact = false, dark = false }: { compact?: boolean; dark?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5 select-none">
      <svg
        width="30"
        height="24"
        viewBox="0 0 36 28"
        fill="none"
        aria-hidden="true"
        className="shrink-0"
      >
        <defs>
          <linearGradient id="mmBrandGrad" x1="2" y1="24" x2="34" y2="4" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#2854DA" />
            <stop offset="100%" stopColor="#604AE6" />
          </linearGradient>
        </defs>
        <path
          d="M3 24L9.5 5.5L18 19.5L26.5 5.5L33 24"
          stroke="url(#mmBrandGrad)"
          strokeWidth="3.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {!compact && (
        <span className="inline-flex items-baseline gap-1">
          <span
            className="mm-heading text-[20px] leading-none tracking-tight"
            style={{ color: dark ? '#F4F7FF' : 'var(--mm-text)' }}
          >
            MindMeet
          </span>
          <span
            className="text-[11px] font-bold tracking-wide"
            style={{ color: dark ? '#9DBAFF' : 'var(--mm-accent)' }}
          >
            AI
          </span>
        </span>
      )}
    </span>
  );
}
