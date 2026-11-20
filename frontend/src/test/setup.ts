import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll, expect } from 'vitest'
import * as axeMatchers from 'vitest-axe/matchers'
import type { AxeMatchers } from 'vitest-axe/matchers'
import { server } from './server'

// `vitest-axe@0.1.0` ships two problems with this project's Vitest 4:
// - Its `vitest-axe/extend-expect` entry's compiled JS
//   (`dist/extend-expect.js`) is empty — a packaging bug — so importing it
//   registers no matcher at runtime. The matcher is registered correctly
//   below instead, straight from `vitest-axe/matchers` (which does ship
//   real code).
// - Its own type augmentation targets the old `Vi.Assertion` namespace
//   (pre-Vitest-3 API). Vitest 4's `expect` types live on `Assertion` in
//   the `vitest` module itself (the same pattern
//   `@testing-library/jest-dom/types/vitest.d.ts` uses for its own
//   matchers), so that augmentation never applies here. Declare it that way
//   ourselves instead of relying on the package's.
declare module 'vitest' {
  // eslint-disable-next-line @typescript-eslint/no-empty-object-type, @typescript-eslint/no-unused-vars, @typescript-eslint/no-explicit-any -- merging-interface augmentation: `T` and `any` must match vitest's own `Assertion<T = any>` exactly (TS2428), and the body is necessarily empty since `AxeMatchers` supplies every member.
  interface Assertion<T = any> extends AxeMatchers {}
  // eslint-disable-next-line @typescript-eslint/no-empty-object-type -- same merging-interface augmentation as above.
  interface AsymmetricMatchersContaining extends AxeMatchers {}
}

expect.extend(axeMatchers)

// jsdom has no ResizeObserver implementation. `cmdk`'s `Command.List`
// observes its own size to drive a CSS variable used for animation, which
// crashes in tests without this stub.
if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

// jsdom also has no layout engine, so it doesn't implement `scrollIntoView`,
// which `cmdk` calls to keep the selected item in view.
if (typeof Element.prototype.scrollIntoView !== 'function') {
  Element.prototype.scrollIntoView = () => {}
}

// jsdom has no IntersectionObserver implementation. Job.tsx's
// scroll-triggered pagination uses one directly (no npm dependency) to watch
// a sentinel element. This default stub is enough to let any page mount
// without crashing; a test that needs to simulate the sentinel intersecting
// should install its own `vi.stubGlobal('IntersectionObserver', ...)` that
// captures the callback (see Job.test.tsx) rather than relying on this one.
if (typeof globalThis.IntersectionObserver === 'undefined') {
  globalThis.IntersectionObserver = class IntersectionObserver {
    constructor() {}
    root = null
    rootMargin = ''
    scrollMargin = ''
    thresholds: ReadonlyArray<number> = []
    observe() {}
    unobserve() {}
    disconnect() {}
    takeRecords(): IntersectionObserverEntry[] {
      return []
    }
  }
}

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

// `@testing-library/react`'s automatic afterEach(cleanup) relies on detecting
// global test hooks, which aren't available here since vitest.config.ts sets
// `test.globals: false`. Unmount after every test explicitly so DOM from one
// test doesn't leak into the next.
afterEach(() => cleanup())
