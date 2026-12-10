"""Config loading. Everything the business owns (thresholds, weights, budgets) lives in YAML."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent

# Tool calls a single job may make in total. Shared by the runner, the approval path (which starts a
# fresh ledger) and the receipt audit, so the three cannot drift apart.
JOB_BUDGET = 20


def path(*parts: str) -> Path:
    return ROOT.joinpath(*parts)


@lru_cache(maxsize=None)
def load_yaml(rel: str) -> Any:
    with path(rel).open() as f:
        return yaml.safe_load(f)


@lru_cache(maxsize=None)
def load_json(rel: str) -> Any:
    with path(rel).open() as f:
        return json.load(f)


def lanes() -> dict:
    return load_yaml("config/lanes.yaml")


def alarms() -> dict:
    return load_yaml("config/alarms.yaml")


def models() -> dict:
    return load_yaml("config/models.yaml")


def context_cfg() -> dict:
    return load_yaml("config/context.yaml")


def gates() -> dict:
    return load_yaml("config/gates.yaml")


def write_allowlist() -> dict:
    return load_yaml("tools/write_allowlist.yaml") or {}


def policy_rules() -> list[dict]:
    return load_json("data/policy_rules.json")["rules"]


def policy_family(subclass: str) -> str:
    prefix = subclass.split(".", 1)[0]
    return {"knife": "knives", "alcohol": "alcohol"}.get(prefix, "general")
