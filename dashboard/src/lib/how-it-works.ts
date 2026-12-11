/**
 * Text of the public "How it works" page. Every figure is copied, character for character, from
 * bench/results/summary.md (simulation, fresh evaluation seeds 4000-4149); tests/how-it-works.test.tsx checks the
 * tables and the pooled benign line against that file, so a new benchmark run that changes them fails the test.
 */

export const REPORT_URL = "/benchmark-summary.txt"

export const RESULTS_SOURCE =
  "Simulation: synthetic captures from the project's own simulator, no radio hardware. 150 runs per scenario on fresh evaluation seeds 4000-4149, simulated once after the thresholds were frozen."

export type ResultTable = {
  id: string
  title: string
  header: [string, string, string, string]
  rows: [string, string, string, string][]
  /** The line under the table in the report, copied as it is there. */
  note: string
}

const HEADER: ResultTable["header"] = ["Scenario", "gateway alone", "gateway + 1 node", "gateway + 2 nodes"]

/** Section 2 of the report: alarms per attack scenario. */
export const ALARM_TABLE: ResultTable = {
  id: "alarms",
  title: "Alarms per attack scenario",
  header: HEADER,
  rows: [
    ["A1 Passive twin: own BSSID, home SSID, beacons only (n=150)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)"],
    ["A2 Cloned BSSID, different hardware (n=150)", "96.0% (91.5%-98.2%)", "99.3% (96.3%-99.9%)", "100.0% (97.5%-100.0%)"],
    ["A3 Cloned BSSID and cloned elements (n=150)", "92.7% (87.3%-95.9%)", "99.3% (96.3%-99.9%)", "99.3% (96.3%-99.9%)"],
    ["A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150)", "85.3% (78.8%-90.1%)", "96.7% (92.4%-98.6%)", "98.7% (95.3%-99.6%)"],
    ["A5 Downgrade twin: home SSID with WPA2-only (n=150)", "48.0% (40.2%-55.9%)", "49.3% (41.4%-57.3%)", "49.3% (41.4%-57.3%)"],
    ["A6 Client downgrade in transition mode (probe-response twin) (n=150)", "89.3% (83.4%-93.3%)", "98.7% (95.3%-99.6%)", "99.3% (96.3%-99.9%)"],
    ["A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150)", "92.0% (86.5%-95.4%)", "99.3% (96.3%-99.9%)", "100.0% (97.5%-100.0%)"],
    ["A8 Lure twin: own BSSID, client capture without deauthentication (n=150)", "2.0% (0.7%-5.7%)", "3.3% (1.4%-7.6%)", "3.3% (1.4%-7.6%)"],
  ],
  note: "Cells: alarm detection rate (95% interval). A1 is a twin that only beacons. By design it raises a notice; it can alarm only on passive evidence (open security, which about half of the A1 runs advertise), and only if that evidence reaches `theta_alarm` (0.9).",
}

/** Section 3 of the report: notices per attack scenario. */
export const NOTICE_TABLE: ResultTable = {
  id: "notices",
  title: "Notices per attack scenario",
  header: HEADER,
  rows: [
    ["A1 Passive twin: own BSSID, home SSID, beacons only (n=150)", "75.3% (67.9%-81.5%)", "92.0% (86.5%-95.4%)", "95.3% (90.7%-97.7%)"],
    ["A2 Cloned BSSID, different hardware (n=150)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)"],
    ["A3 Cloned BSSID and cloned elements (n=150)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)"],
    ["A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)"],
    ["A5 Downgrade twin: home SSID with WPA2-only (n=150)", "35.3% (28.1%-43.3%)", "44.7% (36.9%-52.7%)", "46.7% (38.9%-54.6%)"],
    ["A6 Client downgrade in transition mode (probe-response twin) (n=150)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)", "0.0% (0.0%-2.5%)"],
    ["A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150)", "72.0% (64.3%-78.6%)", "93.3% (88.2%-96.3%)", "95.3% (90.7%-97.7%)"],
    ["A8 Lure twin: own BSSID, client capture without deauthentication (n=150)", "73.3% (65.7%-79.8%)", "92.7% (87.3%-95.9%)", "95.3% (90.7%-97.7%)"],
  ],
  note: "Share of attack runs with a notice on the attacker's BSSID (twins that clone a home BSSID never raise a notice; their cells are 0% by design).",
}

/** Section 4 of the report, the pooled line for benign homes. */
export const BENIGN_POOLED =
  "All benign scenarios pooled: false alarms gateway alone 0 in 6.67 simulated days (0.00 per day), gateway + 1 node 3 in 6.67 simulated days (0.45 per day), gateway + 2 nodes 4 in 6.67 simulated days (0.60 per day); notices gateway alone 134 (20.10 per day), gateway + 1 node 232 (34.80 per day), gateway + 2 nodes 264 (39.60 per day)."

/** Evidence of harm that can raise an alarm on a BSSID that is not the home's (wording from the report's protocol
 * section; element_copy from the cloud's explanation templates). */
export const EVIDENCE = [
  {
    id: "spoofed_deauth",
    label: "Spoofed disconnect",
    body: "Deauthentication or disassociation in a home access point's name that it did not send.",
  },
  {
    id: "client_capture",
    label: "Client capture",
    body: "A home client joins it and does not come back.",
  },
  {
    id: "rsn_downgrade",
    label: "Security downgrade",
    body: "Open or TKIP, or no SAE in a WPA3-only home. A WPA2 advert in a transition-mode home no longer counts.",
  },
  {
    id: "element_copy",
    label: "Copied beacon contents",
    body: "The other network's beacons are a near-exact copy of the home access point's. A neighbour's own equipment rarely does this.",
  },
] as const

/** The handover's summary of what the simulation shows, copied as written there. */
export const STANDING = [
  {
    label: "Proven",
    body: "a mesh node hears a twin the gateway cannot hear; active twins are caught even with their own BSSID.",
  },
  { label: "Unproven", body: "signal geometry." },
  { label: "Not covered", body: "passive and lure twins with their own BSSID (notice only)." },
] as const
