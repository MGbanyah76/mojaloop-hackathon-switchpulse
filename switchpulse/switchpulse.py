#!/usr/bin/env python3
"""SwitchPulse command line.

  python switchpulse.py check                  verify Grafana, data sources, metrics, ledger tables, clock
  python switchpulse.py baseline               measure normal behaviour (needs normal load running)
  python switchpulse.py render                 build dashboard + alert rules into build/
  python switchpulse.py deploy [--dry-run]     push folder, contact point, dashboard, rules to Grafana
  python switchpulse.py incident [--minutes N] print the affected scope for a support ticket

Options common to all commands:
  --profile local|sandbox   overlay config/<profile>.yaml on config/switchpulse.yaml
  --env-file PATH           read KEY=VALUE settings (default: .env)
"""
import argparse
import logging
import os
import sys

from pulse.commands import _parse_time, baseline, check, deploy, incident
from pulse.config import Config, ConfigError, load_env_file
from pulse.grafana import Grafana, GrafanaError
from pulse.render import Renderer

ROOT = os.path.dirname(os.path.abspath(__file__))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="switchpulse", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="config overlay: config/<profile>.yaml")
    ap.add_argument("--config", help="path to switchpulse.yaml")
    ap.add_argument("--env-file", default=os.path.join(ROOT, ".env"))
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    b = sub.add_parser("baseline")
    b.add_argument("--start", help="window start, ISO time (UTC if no zone)")
    b.add_argument("--end", help="window end, ISO time (default: now)")
    b.add_argument("--force", action="store_true", help="save even if the window fails the quality checks")
    r = sub.add_parser("render")
    r.add_argument("--out", default=os.path.join(ROOT, "build"))
    d = sub.add_parser("deploy")
    d.add_argument("--dry-run", action="store_true")
    i = sub.add_parser("incident")
    i.add_argument("--minutes", type=int, default=15)
    i.add_argument("--out", help="also write the summary to this file")
    i.add_argument("--participant", help="filter affected transfers to this DFSP")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(levelname)s %(message)s")
    load_env_file(a.env_file)
    try:
        cfg = Config.load(a.config, a.profile or os.environ.get("SWITCHPULSE_PROFILE"), ROOT)
        if a.cmd == "render":
            for p in Renderer(cfg).write_all(a.out):
                print(f"wrote {p}")
            return 0
        gf = Grafana()
        if a.cmd == "check":
            n = check(cfg, gf)
            print(f"\n{n} problem(s) found" if n else "\nAll checks passed")
            return 1 if n else 0
        if a.cmd == "baseline":
            end = _parse_time(a.end) if a.end else None
            start = _parse_time(a.start) if a.start else None
            baseline(cfg, gf, end=end, start=start, force=a.force)
            print("Next: python switchpulse.py deploy   (thresholds and baseline lines are recalculated)")
            return 0
        if a.cmd == "deploy":
            deploy(cfg, gf, dry_run=a.dry_run)
            return 0
        if a.cmd == "incident":
            text = incident(cfg, gf, a.minutes, participant=a.participant)
            if a.out:
                open(a.out, "w").write(text)
            return 0
    except (ConfigError, GrafanaError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
