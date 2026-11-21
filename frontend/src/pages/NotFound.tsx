import { Link } from 'react-router'
import { EmptyState } from '../components/EmptyState'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

export default function NotFound() {
  useDocumentTitle('Page not found')

  return (
    <EmptyState
      title="Page not found"
      description="The page you're looking for doesn't exist or may have moved."
      action={
        <Link
          to="/"
          className="rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
        >
          Back to Home
        </Link>
      }
    />
  )
}
