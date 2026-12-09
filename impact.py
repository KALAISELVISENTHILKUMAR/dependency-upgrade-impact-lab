"""Evaluate synthetic staged dependency upgrades; never fetch or deploy packages."""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
CLAUSE = re.compile(r"(==|>=|<=|>|<)\s*(\d+\.\d+\.\d+)")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def obj(value, keys, label):
    require(isinstance(value, dict) and set(value) == set(keys), f"invalid {label} fields")
    return value


def ident(value):
    require(isinstance(value, str) and ID.fullmatch(value), "invalid identifier")
    return value


def version(value):
    require(isinstance(value, str) and VERSION.fullmatch(value), "version must be exact numeric major.minor.patch")
    return tuple(map(int, value.split(".")))


def meets(actual, spec):
    require(isinstance(spec, str) and spec.strip(), "compatibility constraint must be nonempty")
    actual = version(actual)
    results = []
    for raw in spec.split(","):
        m = CLAUSE.fullmatch(raw.strip())
        require(m is not None, f"invalid compatibility clause {raw!r}")
        op, expected = m.groups()
        expected = version(expected)
        results.append({"==": actual == expected, ">=": actual >= expected,
                        "<=": actual <= expected, ">": actual > expected, "<": actual < expected}[op])
    return all(results)


def read(path):
    def pairs(rows):
        d = {}
        for key, value in rows:
            require(key not in d, f"duplicate JSON key {key}")
            d[key] = value
        return d
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=pairs)


def validate(data):
    obj(data, ("catalog", "services", "baseline", "policy", "stages"), "plan")
    catalog, services, baseline = (data[k] for k in ("catalog", "services", "baseline"))
    require(all(isinstance(x, dict) and x for x in (catalog, services, baseline)), "missing catalog, service or baseline")
    require(set(catalog) == set(baseline), "baseline needs one selected version for every known package")

    def requirements(deps):
        require(isinstance(deps, dict), "requirements must map package IDs to constraints")
        for pkg, spec in deps.items():
            require(pkg in catalog, f"unknown reference {pkg}")
            meets("0.0.0", spec)  # Parse every clause even when the result is false.

    for pkg, variants in catalog.items():
        ident(pkg)
        require(isinstance(variants, dict) and variants, f"empty package {pkg}")
        for v, deps in variants.items():
            version(v)
            requirements(deps)
        require(isinstance(baseline[pkg], str) and baseline[pkg] in variants, f"unknown baseline version for {pkg}")

    for service, config in services.items():
        ident(service)
        obj(config, ("tier", "requires"), "service")
        require(config["tier"] in ("red", "standard"), "tier must be red or standard")
        requirements(config["requires"])

    policy = obj(data["policy"], ("red_quorum", "approvers"), "policy")
    quorum, approvers = policy["red_quorum"], policy["approvers"]
    require(type(quorum) is int and 1 <= quorum <= 10 and isinstance(approvers, list) and
            len({ident(a) for a in approvers}) == len(approvers) and len(approvers) >= quorum,
            "invalid approval policy")

    stages = data["stages"]
    require(isinstance(stages, list) and stages, "at least one stage required")
    ids = set()
    for stage in stages:
        obj(stage, ("id", "requester", "set_versions", "approvals"), "stage")
        sid = ident(stage["id"])
        ident(stage["requester"])
        require(sid not in ids, "duplicate stage ID")
        ids.add(sid)
        changes = stage["set_versions"]
        require(isinstance(changes, dict) and changes, "stage must name changed packages")
        for pkg, v in changes.items():
            require(pkg in catalog and isinstance(v, str) and v in catalog[pkg], f"unknown stage package/version: {pkg}")
        approvals = stage["approvals"]
        require(isinstance(approvals, dict), "approvals must be grouped by exact service")
        for service, votes in approvals.items():
            require(service in services and isinstance(votes, list) and
                    len({ident(v) for v in votes}) == len(votes), "invalid/duplicate approval")
    return catalog, services, baseline, policy, stages


def graph(catalog, selected):
    out = {p: options[selected[p]] for p, options in catalog.items()}
    stack, finished, layers = [], set(), {}

    def visit(node):
        if node in stack:
            raise ValueError("dependency cycle: " + " -> ".join(stack[stack.index(node):] + [node]))
        if node in finished:
            return layers[node]
        stack.append(node)
        layers[node] = max((visit(dep) + 1 for dep in sorted(out[node])), default=0)
        stack.pop()
        finished.add(node)
        return layers[node]

    for node in sorted(out):
        visit(node)
    return out, layers


def walk(service, direct, network, selected):
    """Return deterministic shortest reachable paths and incompatible exact edges."""
    q = deque((pkg, (f"service:{service}", pkg)) for pkg in sorted(direct))
    reach = {}
    while q:
        pkg, path = q.popleft()
        if pkg in reach:
            continue
        reach[pkg] = path
        q.extend((dep, (*path, dep)) for dep in sorted(network[pkg]) if dep not in reach)
    edges = [(f"service:{service}", pkg, (f"service:{service}", pkg), constraint)
             for pkg, constraint in sorted(direct.items())]
    edges.extend((pkg, dep, (*reach[pkg], dep), spec) for pkg in sorted(reach)
                 for dep, spec in sorted(network[pkg].items()))
    broken = [{"consumer": parent, "dependency": dep, "selected": selected[dep],
               "constraint": spec, "path": list(path)}
              for parent, dep, path, spec in edges if not meets(selected[dep], spec)]
    return reach, sorted(broken, key=lambda issue: issue["path"])


def evaluate(data):
    catalog, services, selected, policy, stages = validate(data)
    network, _ = graph(catalog, selected)
    previous = {}
    for service, config in sorted(services.items()):
        reach, broken = walk(service, config["requires"], network, selected)
        require(not broken, f"baseline is incompatible for {service}")
        previous[service] = reach

    records = []
    for stage in stages:
        candidate = {**selected, **stage["set_versions"]}
        changed = {pkg for pkg, value in stage["set_versions"].items() if value != selected[pkg]}
        require(changed, f"stage {stage['id']} makes no version change")
        network, ranks = graph(catalog, candidate)
        impacted = []
        candidate_reach = {}
        for service, config in sorted(services.items()):
            reach, broken = walk(service, config["requires"], network, candidate)
            candidate_reach[service] = reach
            affected = set(previous[service]).union(reach).intersection(changed)
            if not (affected or broken):
                continue
            red = config["tier"] == "red"
            received = set(stage["approvals"].get(service, []))
            qualified = sorted(received.intersection(policy["approvers"]) - {stage["requester"]})
            if not red:
                approval = "not-required"
            elif len(qualified) >= policy["red_quorum"] and len(qualified) == len(received):
                approval = "met"
            else:
                approval = "blocked"
            impacted.append({"service": service, "tier": config["tier"], "approval": approval,
                             "qualifying_reviewers": qualified if red else [],
                             "upgrade_witnesses": [{"package": pkg, "from": selected[pkg],
                                  "to": candidate[pkg],
                                  "path": list(reach.get(pkg, previous[service].get(pkg)))}
                                  for pkg in sorted(affected)],
                             "incompatibilities": broken})
        waves = []
        for level in sorted({ranks[pkg] for pkg in changed}):
            waves.append({"order": len(waves) + 1, "validate_packages": sorted(
                pkg for pkg in changed if ranks[pkg] == level)})
        if impacted:
            waves.append({"order": len(waves) + 1, "retest_services": [r["service"] for r in impacted]})
        blocked = any(r["incompatibilities"] or r["approval"] == "blocked" for r in impacted)
        records.append({"stage": stage["id"], "decision": "block" if blocked else "eligible",
                        "impact": impacted, "test_waves": waves})
        if blocked:
            return {"decision": "block", "stages": records,
                    "deferred_stages": [item["id"] for item in stages[len(records):]]}
        selected, previous = candidate, candidate_reach
    return {"decision": "eligible", "stages": records, "deferred_stages": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    args = parser.parse_args()
    try:
        output = evaluate(read(args.plan))
    except (OSError, TypeError, ValueError, KeyError, RecursionError) as exc:
        print(f"Invalid upgrade plan: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2, sort_keys=True))
    return int(output["decision"] == "block")


if __name__ == "__main__":
    sys.exit(main())
