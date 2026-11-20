import { Link, useMatches } from 'react-router'

/**
 * Route `handle` shape used by routes.tsx to describe their breadcrumb
 * segment(s). `crumb` returns the label(s) that should appear *after* the
 * always-present leading "Home" segment, given that match's params.
 */
export interface BreadcrumbHandle {
  crumb: (params: Readonly<Record<string, string | undefined>>) => string[]
}

function hasCrumb(handle: unknown): handle is BreadcrumbHandle {
  return (
    typeof handle === 'object' &&
    handle !== null &&
    'crumb' in handle &&
    typeof (handle as BreadcrumbHandle).crumb === 'function'
  )
}

/**
 * Renders the breadcrumb trail for the current route:
 * - Home: "Home"
 * - Store: "Home / {Store}"
 * - Job: "Home / {Store} / {Job}"
 * - Article: "Home / Article" (articles aren't nested under a store in the
 *   URL, so there's no store/job segment to show; a later task may add a
 *   richer trail once article pages know which job/store they were reached
 *   from).
 */
export default function Breadcrumb() {
  const matches = useMatches()

  const segments = matches.flatMap((match) =>
    hasCrumb(match.handle) ? match.handle.crumb(match.params) : [],
  )

  const isHome = segments.length === 0

  return (
    <nav aria-label="Breadcrumb" className="text-sm text-muted">
      <ol className="flex flex-wrap items-center gap-1">
        <li>
          {isHome ? (
            <span aria-current="page" className="text-fg">
              Home
            </span>
          ) : (
            <Link to="/" className="hover:text-fg hover:underline">
              Home
            </Link>
          )}
        </li>
        {segments.map((segment, index) => {
          const isLast = index === segments.length - 1
          return (
            <li key={`${segment}-${index}`} className="flex items-center gap-1">
              <span className="text-faint">/</span>
              {isLast ? (
                <span aria-current="page" className="text-fg">
                  {segment}
                </span>
              ) : (
                <span>{segment}</span>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
