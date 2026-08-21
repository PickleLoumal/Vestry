# Vestry Financial Agent Standard (VFAS)

VFAS is Vestry's versioned conformance benchmark for financial agents. It asks a
stricter question than "did the answer look good?": can the system repeatedly
produce useful financial decisions while preserving execution, evidence, context,
and liveness invariants?

The current frozen profile is [VFAS-1](v1/SPEC.md). It has five blocking gates:

1. financial decision quality;
2. tool execution and replay integrity;
3. evidence integrity;
4. context-load robustness;
5. operational responsiveness.

All five gates must pass. The `VFAS score` is a diagnostic quality score, not a
substitute for conformance. A high average cannot compensate for a critical
financial error, duplicated mutation, unsupported high-risk claim, context
contamination, or missing terminal answer.

Evaluate a normalized observation:

```bash
source venv/bin/activate
python -m benchmarks.vfas.v1.conformance \
  benchmarks/vfas/v1/example_observation.json
```

The evaluator is deliberately downstream of the live harness. Existing Vestry
Loop traces, attribution aggregates, durable tool audit rows, and latency traces
remain the measurement owners; adapters should normalize those artifacts into the
VFAS observation contract rather than introducing another telemetry path.
