import * as React from "react"

/** Sets the browser tab title, e.g. "Fleet · TwinSpotter". */
export function usePageTitle(title: string | null) {
  React.useEffect(() => {
    document.title = title ? `${title} · TwinSpotter` : "TwinSpotter · Radio-layer security for home Wi-Fi"
  }, [title])
}
