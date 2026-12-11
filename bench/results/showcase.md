# Showcase dataset for the live service (simulation)

`showcase_events.jsonl` is simulated fleet data for the live demo at https://twinspotter.pallabdas.me. It is not radio traffic and no real home is in it.

## How it was made

- `python -m bench.showcase` (this file is written by the same command). 134 homes, each simulated once by `twinspotter_sim` (seeds 6000-6133, outside the development seeds 0-39, the demo seeds 5000-5019 and every evaluation range: 2000-2149, 3000-3149, 4000-4149), then read by the edge engine with the frozen parameters in `frozen_params.json`.
- Each run's base time places it on a seven-day timeline starting 2026-12-04T00:00:00Z. Notices and alarms keep the times and bodies the engine produced.
- The engine sends one readiness report and one heartbeat per run. The readiness report is re-timed to the home's onboarding (2 to 5 hours into the week) and the heartbeat is repeated every three hours for the week. Copies get a new `event_id` and `ts`; their bodies are the engine's, unchanged, so a home's heartbeat figures are the same all week.
- The first 2 hours of the week are the live block: a campaign that unfolds over an hour (one active twin across four homes of bldg-04) and single-home events (a new same-name neighbour, a client downgrade, a passive twin, a downgrade twin). The cloud's replay mode (`TWINSPOTTER_REPLAY=1`) seeds the rest of the week as history ending at the current time, then drips the live block and loops over the week with fresh event IDs and current timestamps.
- Contract problems found by the validator: 0. Generation took 23 s with 9 worker processes on a laptop.

## What is in it

- Homes: 134; buildings: 8 (bldg-01, bldg-02, bldg-03, bldg-04, bldg-05, bldg-06, bldg-07, bldg-08); stand-alone homes: 40.
- Deployments: gateway + 2 nodes 98, gateway + 1 node 25, gateway alone 11.
- Events: 7684 (2.19 MB). By type: downgrade_attempt 3, heartbeat 7504, readiness_report 134, twin_detected 43.
- Incidents by kind: alarm 21, notice 17, warning 8.
- Scenarios (homes): A1 3, A2 9, A3 1, A4 3, A5 3, A6 3, A7 7, A8 1, B0 20, B1 6, B2 21, B3 23, B4 13, B5 12, B6 4, B7 5.
- Homes where a notice and an alarm were both raised (escalation): home-1001, home-1002, home-1003, home-1004, home-1013, home-1014, home-1015.
- Benign homes with an alarm (false alarms, kept as the engine produced them): none.

## Campaigns (one attacker, several homes of one building)

| Campaign | Building | Scenario | Homes | Alarms | Notices | First event |
|---|---|---|---|---|---|---|
| live campaign: active twin, own BSSID | bldg-04 | A7 | 4 | 4 | 4 | 2026-12-04T00:09:07Z |
| cloned BSSID | bldg-02 | A2 | 5 | 4 | 0 | 2026-12-05T14:12:45Z |
| careful twin | bldg-06 | A4 | 3 | 2 | 0 | 2026-12-07T21:33:00Z |
| active twin, own BSSID | bldg-01 | A7 | 3 | 3 | 3 | 2026-12-08T02:17:43Z |
| cloned BSSID, last day | bldg-08 | A2 | 4 | 4 | 0 | 2026-12-10T13:02:46Z |

## Homes with incidents

| Home | Building | Scenario | Deployment | Incidents (type, kind, ts) |
|---|---|---|---|---|
| home-1001 | bldg-04 | A7 | gw+2 | twin_detected notice 2026-12-04T00:09:07Z; twin_detected alarm 2026-12-04T00:09:15Z |
| home-1002 | bldg-04 | A7 | gw+2 | twin_detected notice 2026-12-04T00:20:35Z; twin_detected alarm 2026-12-04T00:20:48Z |
| home-1003 | bldg-04 | A7 | gw+2 | twin_detected notice 2026-12-04T00:34:01Z; twin_detected alarm 2026-12-04T00:34:18Z |
| home-1004 | bldg-04 | A7 | gw+2 | twin_detected notice 2026-12-04T00:50:20Z; twin_detected alarm 2026-12-04T00:50:26Z |
| home-1005 | bldg-02 | A2 | gw+2 | twin_detected warning 2026-12-05T14:12:45Z |
| home-1006 | bldg-02 | A2 | gw+2 | twin_detected alarm 2026-12-05T14:37:44Z |
| home-1007 | bldg-02 | A2 | gw+2 | twin_detected alarm 2026-12-05T15:03:09Z |
| home-1008 | bldg-02 | A2 | gw+2 | twin_detected alarm 2026-12-05T15:28:26Z |
| home-1009 | bldg-02 | A2 | gw+2 | twin_detected alarm 2026-12-05T15:53:07Z |
| home-1010 | bldg-06 | A4 | gw+2 | twin_detected warning 2026-12-07T21:33:00Z |
| home-1011 | bldg-06 | A4 | gw+2 | twin_detected alarm 2026-12-07T22:13:23Z |
| home-1012 | bldg-06 | A4 | gw+2 | twin_detected alarm 2026-12-07T22:52:53Z |
| home-1013 | bldg-01 | A7 | gw+2 | twin_detected notice 2026-12-08T02:17:43Z; twin_detected alarm 2026-12-08T02:18:00Z |
| home-1014 | bldg-01 | A7 | gw+2 | twin_detected notice 2026-12-08T02:47:45Z; twin_detected alarm 2026-12-08T02:48:01Z |
| home-1015 | bldg-01 | A7 | gw+2 | twin_detected notice 2026-12-08T03:17:44Z; twin_detected alarm 2026-12-08T03:17:59Z |
| home-1016 | bldg-08 | A2 | gw+2 | twin_detected alarm 2026-12-10T13:02:46Z |
| home-1017 | bldg-08 | A2 | gw+2 | twin_detected alarm 2026-12-10T13:37:37Z |
| home-1018 | bldg-08 | A2 | gw+2 | twin_detected alarm 2026-12-10T14:13:14Z |
| home-1019 | bldg-08 | A2 | gw+2 | twin_detected alarm 2026-12-10T14:47:33Z |
| home-1020 | - | B7 | gw+2 | twin_detected notice 2026-12-04T00:08:02Z |
| home-1021 | - | A6 | gw+2 | twin_detected warning 2026-12-04T00:27:52Z; downgrade_attempt warning 2026-12-04T00:27:52Z |
| home-1022 | - | A1 | gw+2 | twin_detected notice 2026-12-04T01:12:33Z |
| home-1023 | - | A5 | gw+2 | twin_detected alarm 2026-12-04T01:39:14Z |
| home-1024 | bldg-05 | A6 | gw+1 | twin_detected warning 2026-12-05T09:39:26Z; downgrade_attempt warning 2026-12-05T09:39:27Z |
| home-1025 | bldg-03 | A6 | gw+2 | downgrade_attempt warning 2026-12-09T04:51:29Z; twin_detected warning 2026-12-09T04:51:30Z |
| home-1026 | bldg-05 | A5 | gw+2 | twin_detected alarm 2026-12-06T07:14:43Z |
| home-1027 | - | A5 | gw+2 | twin_detected alarm 2026-12-10T09:39:18Z |
| home-1028 | bldg-05 | A1 | gw+2 | twin_detected notice 2026-12-04T19:14:44Z |
| home-1029 | bldg-07 | A1 | gw+2 | twin_detected notice 2026-12-08T16:51:16Z |
| home-1030 | - | A3 | gw+2 | twin_detected alarm 2026-12-07T02:26:48Z |
| home-1031 | - | A8 | gw | twin_detected notice 2026-12-09T19:15:17Z |
| home-1035 | bldg-05 | B7 | gw+2 | twin_detected notice 2026-12-08T23:11:03Z |
| home-1036 | bldg-06 | B6 | gw+2 | twin_detected notice 2026-12-05T00:11:29Z |
| home-1037 | - | B6 | gw+1 | twin_detected notice 2026-12-08T09:35:18Z |
| home-1042 | bldg-06 | B1 | gw+1 | twin_detected notice 2026-12-09T12:28:41Z |
| home-1045 | bldg-02 | B1 | gw+2 | twin_detected notice 2026-12-09T05:19:41Z |
