import * as React from "react"

/** Increments on every poll while the tab is visible. Live queries add it to their dependencies. */
export const LiveTickContext = React.createContext(0)

/** Seconds between polls of the Fleet API. */
export const POLL_MS = 12_000

/** Increments after every triage action, so every mounted query refetches at once. */
export const RefreshContext = React.createContext(0)
