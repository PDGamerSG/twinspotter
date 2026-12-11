import { Navigate, Route, Routes } from "react-router"

import { AppShell } from "@/components/app-shell"
import { BuildingsRoute } from "@/pages/buildings"
import { CampaignsPage } from "@/pages/campaigns"
import { ExplorerPage } from "@/pages/explorer"
import { FleetPage } from "@/pages/fleet"
import { HealthPage } from "@/pages/health"
import { HomeIndex, HomePage } from "@/pages/home"
import { IntegrationsPage } from "@/pages/integrations"
import { HouseholdPage } from "@/pages/household"
import { IncidentReportPage } from "@/pages/incident-report"
import { HowItWorksPage } from "@/pages/how-it-works"
import { LandingPage } from "@/pages/landing"
import { PrivacyPage } from "@/pages/privacy"

export function App() {
  return (
    <Routes>
      <Route index element={<LandingPage />} />
      <Route path="how-it-works" element={<HowItWorksPage />} />
      <Route element={<AppShell />}>
        <Route path="fleet" element={<FleetPage />} />
        <Route path="homes" element={<HomeIndex />} />
        <Route path="homes/:homeId" element={<HomePage />} />
        <Route path="campaigns" element={<CampaignsPage />} />
        <Route path="buildings/:buildingId?" element={<BuildingsRoute />} />
        <Route path="explorer" element={<ExplorerPage />} />
        <Route path="health" element={<HealthPage />} />
        <Route path="integrations" element={<IntegrationsPage />} />
        <Route path="privacy" element={<PrivacyPage />} />
      </Route>
      <Route path="h/:token" element={<HouseholdPage />} />
      <Route path="incidents/:eventId/report" element={<IncidentReportPage />} />
      <Route path="*" element={<Navigate to="/fleet" replace />} />
    </Routes>
  )
}

export default App
