/** Types for the migration what-if (`/v1/homes/{id}/whatif`, `/v1/fleet/whatif`) and the dry-run USP plan
 * (`/v1/homes/{id}/plan/usp`). See cloud/README.md, "Migration what-if". */
import type { Verdict } from "@/lib/api"

export type WhatIfTarget = "current" | "wpa3_transition" | "wpa3_compatibility" | "wpa3_only" | "wifi7_mlo"
export type WhatIfStatus = "fine" | "degraded" | "blocked"
export type Confidence = "high" | "medium" | "low"

export interface WhatIfDevice {
  device_id: string
  vendor: string
  model_hint: string
  wifi_gen: number
  verdict: Verdict
  status: WhatIfStatus
  reason: string
  confidence: Confidence
  missing: string[]
  notes: string[]
}

export interface WhatIfTargetResult {
  target: WhatIfTarget
  label: string
  summary: { fine: number; degraded: number; blocked: number; uncertain: number }
  tr181_mode_enabled: string | null
  is_current: boolean
  can_move: boolean
  rule: string | null
  devices: WhatIfDevice[]
}

export interface Source {
  title: string
  url: string
}

export interface HomeWhatIf {
  home_id: string
  available: boolean
  simulated: boolean
  reason?: string
  report_ts?: string
  security_mode?: string
  device_count?: number
  targets?: WhatIfTargetResult[]
  caveats?: string[]
  sources?: Record<string, Source>
}

export interface WhatIfBlockingModel {
  vendor: string
  model_hint: string
  homes: number
  sole_blocker_homes: number
  devices: number
  missing: Record<string, number>
  low_confidence_devices: number
}

export interface FleetWhatIfTarget {
  target: WhatIfTarget
  label: string
  tr181_mode_enabled: string | null
  summary?: string | null
  homes_ready: number
  homes_ready_pct: number | null
  homes_one_blocker: number
  homes_blocked_low_confidence_only: number
  homes_already_on: number
  devices: { fine: number; degraded: number; blocked: number }
  devices_uncertain: number
  devices_low_confidence: number
  rule: string | null
  blocking_models: WhatIfBlockingModel[]
}

export interface FleetWhatIf {
  simulated: boolean
  homes_evaluated: number
  security_modes: Record<string, number>
  targets: FleetWhatIfTarget[]
  caveats: string[]
}

export interface UspOperation {
  seq: number
  op: "Set"
  obj_path: string
  param: string
  value: string
  required: boolean
  step: number | null
  action: string
  since: string
  note: string
}

export interface UspManualAction {
  step: number | null
  action: string
  detail: string
  note: string
  objects: string[]
}

export interface UspPlan {
  home_id: string
  available: boolean
  dry_run: true
  sent: false
  reason?: string
  message?: string
  data_model?: string
  target: string
  operations?: UspOperation[]
  manual_actions?: UspManualAction[]
  usp_messages?: unknown[]
  allowlist?: { known_neighbours: string[]; version: string | null; delivery: string }
}
