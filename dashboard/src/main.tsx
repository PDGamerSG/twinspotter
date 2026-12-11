import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router"

import "./index.css"
import App from "./App.tsx"
import { LiveProvider } from "@/components/live"
import { TriageProvider } from "@/components/triage"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <LiveProvider>
      <TriageProvider>
        <TooltipProvider>
          <BrowserRouter>
            <App />
            <Toaster position="bottom-right" />
          </BrowserRouter>
        </TooltipProvider>
      </TriageProvider>
    </LiveProvider>
  </StrictMode>
)
