"""Tryn platform plugins (Level 3 — one-click / drop-in integrations).

Each plugin is a thin shell over the Level-1 SDK (:mod:`tryn.client`), turning a
platform's native failure signal into a Tryn report — so a whole class of apps
connects with little or no code:

* :mod:`tryn.plugins.github_actions` — report CI job/step failures from a GitHub
  Actions workflow (paired with the composite ``action.yml``).
* :mod:`tryn.plugins.airflow` — an Airflow ``on_failure_callback`` that heals DAG
  task failures.
* :mod:`tryn.plugins.ci` — a generic CI reporter for any pipeline (GitLab,
  Jenkins, CircleCI…) via env vars.

All of them ultimately call ``/ingest`` on the Tryn server, so they share the
same detect → diagnose → heal pipeline as every other integration.
"""

from tryn.plugins.ci import report_ci_event

__all__ = ["report_ci_event"]
