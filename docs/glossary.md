# Glossary

Terms used in the code and the docs, in plain words.

| Term | Meaning |
| --- | --- |
| Access point | The radio a Wi-Fi network runs on. A home with a gateway and two mesh nodes has three |
| Alarm | An event with evidence of harm (severity `critical` for a twin with its own BSSID). Shown in red |
| Allowlist | BSSIDs of genuine neighbours that use the home's network name. They never raise a notice or an alarm. Served as `known_neighbours`, the key the edge home configuration reads |
| Beacon | The frame an access point sends about ten times a second to announce its network |
| BSSID | The hardware address of one access point. A twin either copies the home's BSSID (cloned) or uses its own |
| Campaign | One transmitter fingerprint seen by two or more homes within a time window. Confirmed when some home raised an alarm or warning about it |
| CEF, OCSF, syslog | Formats that security operations tools import. TwinSpotter exports incidents in all three |
| Consensus | The step that fuses the evidence of every witness in a home into one score and decision (`edge/twinspotter_edge/consensus.py`) |
| Deauthentication | A frame that tells a device to leave a network. An evil twin can forge one in the home access point's name to push a device off; the check for this is `spoofed_deauth` |
| Downgrade | Getting a device to connect with weaker security than the home offers, for example WPA2 instead of WPA3 |
| Evil twin | A fake access point that copies a home's network name, and sometimes its BSSID, to lure devices |
| Evidence bundle | A ZIP of one incident with a SHA-256 manifest, for handing to another team |
| Fleet | All the homes an internet service provider operates. The Fleet service is `cloud/` |
| MCP | Model Context Protocol: a standard way for an AI agent to call tools. TwinSpotter offers twelve read-only tools |
| Mesh node | A second or third access point in a home that extends its Wi-Fi |
| Notice ("To confirm") | A new network with the home's name and a BSSID that is not the home's, with no sign of harm. A question for the household or operator, because a new neighbour looks the same |
| Protected management frames (802.11w) | A WPA3 feature that makes forged deauthentication frames ineffective against devices that use it. Not modelled in the simulator |
| Pseudonym | The 6-character stand-in for a device or client address in every event that leaves the home |
| Ready | The part of the edge engine that reads devices' association requests and reports WPA3 and Wi-Fi 7 readiness |
| SAE | Simultaneous Authentication of Equals, the WPA3 handshake |
| Seed | The number that fixes the randomness of one simulated run. Development seeds 0-39 tuned the engine; evaluation seeds 4000-4149 measured it once |
| TR-181, TR-369 (USP) | Broadband Forum standards: TR-181 is the data model of a home gateway, and TR-369 (User Services Platform) is how an operator's controller reads and sets it |
| Transition Disable | A WPA3 indication that tells devices to stop falling back to WPA2 on this network. The last step of every migration plan |
| Transition mode | A network setting that accepts both WPA2 and WPA3 devices, and so allows downgrades |
| Witness | The listen-only detection software on a gateway or mesh node. It never transmits |
