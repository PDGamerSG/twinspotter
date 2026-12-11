import { Navigate, Route, Routes } from "react-router"

import { AppShell } from "@/components/app-shell"
import { CampaignsPage } from "@/pages/campaigns"
import { FleetPage } from "@/pages/fleet"
import { HomeIndex, HomePage } from "@/pages/home"
import { LandingPage } from "@/pages/landing"

export function App() {
  return (
    <Routes>
      <Route index element={<LandingPage />} />
      <Route element={<AppShell />}>
        <Route path="fleet" element={<FleetPage />} />
        <Route path="homes" element={<HomeIndex />} />
        <Route path="homes/:homeId" element={<HomePage />} />
        <Route path="campaigns" element={<CampaignsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/fleet" replace />} />
    </Routes>
  )
}

export default App
