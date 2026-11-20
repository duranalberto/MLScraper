// Logomark + wordmark shown at the top of the nav rail / mobile header.
export default function Logo() {
  return (
    <div className="flex items-center gap-2">
      <svg
        viewBox="0 0 24 24"
        width="24"
        height="24"
        aria-hidden="true"
        className="shrink-0 text-accent"
      >
        <rect x="2" y="2" width="20" height="20" rx="6" fill="currentColor" />
        <path
          d="M7 16V8l5 5 5-5v8"
          stroke="var(--bg)"
          strokeWidth="1.75"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="none"
        />
      </svg>
      <span className="text-base font-semibold text-fg">MLScraper</span>
    </div>
  )
}
