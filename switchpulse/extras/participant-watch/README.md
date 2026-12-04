# Participant watch (not part of SwitchPulse's two events)

Kept from the original kit for a possible later extension (Track 3 option 2: liquidity warnings). Not started or deployed by SwitchPulse.

`hub-exporter/exporter.py` polls the central-ledger admin API for participants, accounts and limits, publishing position, reserved, NDC, settlement cover, effective limit and utilisation metrics. Authentication is read only from `SWITCHPULSE_ADMIN_API_TOKEN`; it has never been tested against live sandbox credentials. Facilitators must provide the API URL and scrape access before it is enabled.
