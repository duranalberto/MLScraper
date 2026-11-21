import { createBrowserRouter, type RouteObject } from 'react-router'
import Shell from './components/Shell'
import { KNOWN_STORES } from './components/stores'
import Home from './pages/Home'
import Store from './pages/Store'
import Job from './pages/Job'
import Article from './pages/Article'
import NotFound from './pages/NotFound'

function storeDisplayName(storeKey: string | undefined): string {
  return KNOWN_STORES.find((store) => store.storeKey === storeKey)?.displayName ?? storeKey ?? ''
}

// Route tree shared by the real browser router (below) and by tests, which
// build their own `createMemoryRouter` from the same route objects. Each
// route's `handle.crumb` describes the breadcrumb segment(s) it contributes
// after the always-present leading "Home" segment (see Breadcrumb.tsx).
export const routeObjects: RouteObject[] = [
  {
    path: '/',
    element: <Shell />,
    children: [
      {
        index: true,
        element: <Home />,
      },
      {
        path: 'stores/:storeKey',
        element: <Store />,
        handle: {
          crumb: (params: Readonly<Record<string, string | undefined>>) => [
            storeDisplayName(params.storeKey),
          ],
        },
      },
      {
        path: 'stores/:storeKey/jobs/:jobId',
        element: <Job />,
        handle: {
          crumb: (params: Readonly<Record<string, string | undefined>>) => [
            storeDisplayName(params.storeKey),
            `Job ${params.jobId}`,
          ],
        },
      },
      {
        path: 'articles/:articleId',
        element: <Article />,
        handle: {
          crumb: () => ['Article'],
        },
      },
      {
        path: '*',
        element: <NotFound />,
        handle: {
          crumb: () => ['Not found'],
        },
      },
    ],
  },
]

export const router = createBrowserRouter(routeObjects)
