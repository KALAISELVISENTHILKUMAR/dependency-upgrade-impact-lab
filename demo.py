"""Print the complete staged plan and two intentionally blocked alternatives."""
from copy import deepcopy
import json
from pathlib import Path

from impact import evaluate, read

if __name__ == "__main__":
    plan = read(Path(__file__).resolve().parent / "plan.json")
    direct = deepcopy(plan)
    direct["stages"].pop(0)
    missing = deepcopy(plan)
    missing["stages"][0]["approvals"]["checkout"].pop()
    reports = {"approved-bridge": evaluate(plan), "core-first": evaluate(direct),
               "missing-red-review": evaluate(missing)}
    print(json.dumps(reports, indent=2, sort_keys=True))
