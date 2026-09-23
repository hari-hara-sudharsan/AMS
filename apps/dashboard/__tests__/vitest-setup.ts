import '@testing-library/jest-dom'

// jsdom lacks ResizeObserver; Headless UI's Listbox (anchored dropdown) needs it.
if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}
