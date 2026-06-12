"""``tryn`` command-line interface.

Lets non-Python pipelines (CI YAML, shell scripts) report to Tryn without code:

    tryn github --status failure          # GitHub Actions job outcome
    tryn ci --status failed --step build  # any CI system (env-driven)
    tryn report --run r1 --type step_failed --step charge --error "429"

Configuration comes from ``--endpoint`` or the ``TRYN_ENDPOINT`` env var.
"""

from __future__ import annotations

import argparse
import sys

from tryn.client import init


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--endpoint", default=None, help="Tryn server URL (or TRYN_ENDPOINT).")
    p.add_argument("--api-key", default=None, help="Tryn API key (or TRYN_API_KEY).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tryn", description="Tryn self-healing client.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gh = sub.add_parser("github", help="Report a GitHub Actions job outcome.")
    p_gh.add_argument("--status", required=True, help="Job status (e.g. ${{ job.status }}).")
    p_gh.add_argument("--error", default=None)
    _add_common(p_gh)

    p_ci = sub.add_parser("ci", help="Report a generic CI job outcome.")
    p_ci.add_argument("--status", required=True, help="success | failed | started")
    p_ci.add_argument("--run", default=None)
    p_ci.add_argument("--step", default=None)
    p_ci.add_argument("--error", default=None)
    _add_common(p_ci)

    p_rep = sub.add_parser("report", help="Report an arbitrary pipeline event.")
    p_rep.add_argument("--run", required=True)
    p_rep.add_argument("--type", required=True, help="step_started|step_succeeded|step_failed")
    p_rep.add_argument("--step", default=None)
    p_rep.add_argument("--error", default=None)
    _add_common(p_rep)

    args = parser.parse_args(argv)
    client = init(endpoint=args.endpoint, api_key=args.api_key)

    if args.command == "github":
        from tryn.plugins.github_actions import report_github_job

        ok = report_github_job(args.status, error=args.error, client=client)
    elif args.command == "ci":
        from tryn.plugins.ci import report_ci_event

        ok = report_ci_event(
            status=args.status, run_id=args.run, step=args.step, error=args.error, client=client
        )
    else:  # report
        payload = {"error": args.error} if args.error else {}
        ok = client.report(args.run, args.type, step_name=args.step, payload=payload)

    # A reporting failure is non-fatal — never fail the user's CI because Tryn
    # was unreachable. Print a note and exit 0.
    if not ok:
        print("tryn: event not delivered (server unreachable?)", file=sys.stderr)
    else:
        print("tryn: reported")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
