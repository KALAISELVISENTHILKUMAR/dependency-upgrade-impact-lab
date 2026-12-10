# Dependency Upgrade Impact Lab

**Online verification:** [GitHub Actions](https://github.com/KALAISELVISENTHILKUMAR/dependency-upgrade-impact-lab/actions/runs/48584820273) verifies the approved plan and tests compatibility conflicts. It runs on trusted pushes to `main`; it does not deploy a production service.

A transitive dependency can break a service even when it is absent from that service's direct requirements. This lab compares versioned dependency graphs across an ordered upgrade plan, reports a path to each failure, and proposes a dependency-first test sequence. It deals only in supplied synthetic evidence.

## Run offline

Use Python 3.10+ from the repository root. No packages, network, accounts, or credentials are needed.

```sh
python3 impact.py plan.json
python3 demo.py
python3 -m unittest discover -v
```

**Exit 0** means all stages are eligible under the synthetic policy. **1** means a stage was blocked, and later stages are deferred. **2** means input cannot be evaluated: for example, invalid references, versions, constraints or cycles in the baseline or an evaluated stage. The demo prints an eligible path and two denials, exiting 0 if it can produce the report.

## Walk through it in an interview

1. Follow checkout → shop-components → widget-sdk → http-core. The original SDK does not accept core 2.0.0, so upgrading the core first is blocked even with the right reviewers.
2. Show the compatibility bridge: adopt the SDK version that supports both core versions, move the core, then adopt the newer SDK. Stage state is only advanced by an eligible decision.
3. Remove a checkout approval while leaving versions unchanged. Checkout is a red-zone service and requires independent expected reviewer IDs for every stage that affects it. A requester cannot count toward their own stage. Quorum never overrides a proven incompatibility.
4. Compare test waves with the witness. The waves order changed packages by candidate dependency depth, then retest all affected services; the path lets someone check why a service is in that scope.

## Inputs and method

The catalog maps package IDs and versions to requirement maps. The baseline selects one version per package, services name a tier and their direct requirements, and stages explicitly select new versions and red-zone approvals. The evaluator traverses versions inferred from each stage state, rejects graph cycles, and finds each reachable package using a deterministic breadth-first walk. It evaluates reachable edges individually, including indirect dependency constraints. A changed package is attributed to a service if reachable before or after the stage. For incompatibilities, the witness includes a shortest path to the consuming package plus the rejected dependency edge.

Only numeric `major.minor.patch` versions and conjunctions of `==`, `>=`, `<=`, `>`, and `<` are supported. No prerelease versions, disjunction, lockfile resolution, package registries or externally authenticated approval records are implied. The test waves are a plan for checking a candidate snapshot, not proof that separately deploying every package in that order would work. No package downloads, vulnerability scanning or production changes. AI-assisted portfolio lab with synthetic fixtures and local integration tests.

### Streaming CI mode (Linux/macOS or WSL)

`python3 ci_gate.py plan.json --max-seconds 60` reads stdin as JSON Lines.
Each complete line has exactly `request_id` (unique 1–64 character identifier) and
`stages`; the gate flushes a JSON decision while stdin is still open.
Input limit: 128 requests, 64 KiB per line, up to 300 seconds. Close stdin to finish.
Use the individual `passed` field as the per-request gate. Exit 0 means every
decision passed, 1 means at least one block, and 2 means invalid input/configuration
or an incomplete stream. Good decisions do not erase earlier blocks.

The checked-in trusted plan supplies the catalog, baseline and reviewer policy. A CI producer submits only proposal stages. Votes are inherited only for the exact trusted prefix, never accepted from the incoming record. A protected pipeline must create and authenticate the trusted plan; this gate neither installs packages nor attests reviewer identity.

Run `python3 -m unittest -v test_ci_gate` to exercise the CLI with a real producer
that writes and flushes each request before EOF. Baseline one-shot commands are unchanged.
