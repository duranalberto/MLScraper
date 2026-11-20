import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router'
import { router } from './routes'
import { useTheme } from './hooks/useTheme'

const queryClient = new QueryClient()

function App() {
  // useTheme applies the resolved theme to the <html> element itself as a
  // side effect; calling it once here activates that sync for the whole app.
  useTheme()

  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
}

export default App
