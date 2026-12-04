# Participant watch (not part of SwitchPulse's two events)

Kept from the original kit for a possible later extension (Track 3 option 2: liquidity warnings). Not started or deployed by SwitchPulse.

`hub-exporter/exporter.py` polls the central-ledger admin API (`/participants/{name}/positions` and `/limits`) and publishes `hub_participant_position` and `hub_participant_ndc` for Prometheus. Tested only against a mock API. Before using it, move the auth header to an environment variable, and have the facilitators add it as a scrape target.
