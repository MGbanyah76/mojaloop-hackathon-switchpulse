# Participant Watch admin API exporter

The optional `hub-exporter` polls the central-ledger admin API for active participants, positions, accounts and limits. It publishes the inputs used by the Participant Watch dashboard and alerts: position, reserved position, NDC, settlement liquidity cover, effective limit, headroom, utilisation, binding limit and time-to-limit forecast.

Set `SWITCHPULSE_ADMIN_API_URL` to the admin API base URL and, when required, `SWITCHPULSE_ADMIN_API_TOKEN` to a bearer token. Do not put credentials in this file or the exporter YAML. Configure Prometheus to scrape the exporter's `listen_port` (default `9200`), then select `participant_watch.source: admin_api` and run `switchpulse.py check`.

The exporter is optional and does not change participant settings. Its collector has not been validated against live sandbox credentials. Use only a read-only API identity and obtain facilitator approval before any live participant fault test.
