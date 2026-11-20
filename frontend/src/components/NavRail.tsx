import { NavLink } from 'react-router'
import clsx from 'clsx'
import { KNOWN_STORES } from './stores'

const navLinkClassName = ({ isActive }: { isActive: boolean }) =>
  clsx(
    'block rounded-md px-3 py-2 text-sm transition-colors',
    isActive
      ? 'bg-accent-soft text-accent font-medium'
      : 'text-muted hover:bg-surface-2 hover:text-fg',
  )

/**
 * Shared navigation list used both in the always-visible desktop rail and
 * inside the mobile drawer.
 */
export default function NavRail({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex flex-col gap-1">
      <NavLink to="/" end className={navLinkClassName} onClick={onNavigate}>
        Home
      </NavLink>
      <p className="mt-4 px-3 text-xs font-semibold uppercase tracking-wide text-faint">
        Stores
      </p>
      {KNOWN_STORES.map((store) => (
        <NavLink
          key={store.storeKey}
          to={`/stores/${store.storeKey}`}
          className={navLinkClassName}
          onClick={onNavigate}
        >
          {store.displayName}
        </NavLink>
      ))}
    </nav>
  )
}
