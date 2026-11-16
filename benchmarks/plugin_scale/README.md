# Plugin catalog benchmarks

Run these offline benchmarks from the repository root with the repository Python
environment. They generate synthetic metadata, make no external network requests,
and execute no real plugin actions. Each invocation prints local timing samples;
these are not production SLOs or proof of support for 1,000 live MCP servers.

```bash
source venv/bin/activate
PYTHONPATH=. python benchmarks/plugin_scale/tool_catalog_bench.py
PYTHONPATH=. python benchmarks/plugin_scale/skill_catalog_bench.py
PYTHONPATH=. python benchmarks/plugin_scale/platform_runtime_bench.py --plugins 1000
```

## Tool registry microbenchmark

[tool_catalog_bench.py](tool_catalog_bench.py) defaults to 100, 1,000 and 10,000
tools. Use `--tools 1000 10000` to select positive multiples of ten. Each synthetic
plugin has ten searchable tools; every tool has eight input fields and a distinct
schema description, so schema validation does not collapse to one shared input.

The JSONL output measures registry freezing and hashing, cold and warm snapshot
compilation, schema cache counters, BM25 index construction and lookup, lazy
runtime-handler map creation, first wrapper binding, and rendering the bounded
active declarations after supplying every discovered tool reference. ToolDef
construction occurs before the registry timer. The catalog contains only
searchable tools, so its initial provider declaration count is zero; production
requests additionally contain direct core tools.

This benchmark calls the compiler directly. It does not exercise installation,
PluginStore, actor-view invalidation, cross-actor activity, disk catalog loading,
connection startup or the asynchronous platform preparation path. Its warm
compiler time must not be presented as an end-to-end chat preparation time.

## Skill formatter microbenchmark

[skill_catalog_bench.py](skill_catalog_bench.py) renders the real Skill catalog
formatter with 100, 1,000 and 3,000 synthetic manifests. Its JSONL output records
the configured character budget, actual output length, entries retaining
descriptions and formatter duration. Registry construction is outside the timer.
It measures the bounded initial listing, not package installation, skill-body
loading, search recall or provider tokenization.

## Platform preparation benchmark

[platform_runtime_bench.py](platform_runtime_bench.py) exercises the real
PluginStore, package preparation, connection manager, asynchronous PluginPlatform
view preparation, compiler and shared definition caches. `--plugins` accepts
1–2,000 installations, with ten tools per installation. All state lives in a
temporary directory; a fake MCP session returns synthetic tool metadata.

Fixture construction is outside the timers. Packages are prepared normally, then
one actor record and durable/cached catalogs are seeded directly, so this does not measure
the cost of importing 1,000 packages through the public API. Timed scenarios are
cold preparation, unchanged warm preparation, another actor's discovery, a new
private session with unchanged metadata, and one connection's changed catalog.
The script asserts registry reuse for unchanged scenarios, definition reuse for
unaffected connections, one retained current actor view and bounded initial
provider declarations. Use `--plugins 2000` to exceed the default 1,024 in-memory
catalog entries and exercise metadata recovery from durable storage.

Output is one JSON object containing scenario durations, maximum observed event
loop heartbeat delay, retained views/components, accounted cache bytes and Linux
RSS high-water mark. The five-millisecond heartbeat samples scheduling delay;
the RSS high-water mark covers the process lifetime and does not isolate a
particular cache or report current resident memory. Accounted bytes are the cache
weight used for eviction. The fixture keeps prior snapshots alive while checking
definition identity, so those snapshots also contribute to process memory.

This benchmark invokes no real remote action, OAuth flow or HTTP/stdio parser.
It does not measure real connection latency, 1,000 concurrently running servers,
provider rate limits, statistical p95 or long-running memory stability.

## Interpreting measurements

Times are milliseconds; tool declaration sizes are serialized UTF-8 JSON bytes;
skill listing sizes are characters. Rounded `0.0` values mean below the reporting
precision. Neither serialized bytes nor character budgets measure process RSS.
There is one sample per configured size or scenario. Only the platform benchmark
samples event-loop delay and RSS high-water mark; none supplies production p95,
concurrent-user load, long-running soak or external authentication latency.

Record the source revision, command, machine and repeated samples when comparing
changes. Measure large or nested real schemas and the full platform path
separately before setting capacity targets. Preserve samples with that context.

Correctness regressions belong in [tests/plugins](../../tests/plugins),
[test_plugin_scale_runtime.py](../../tests/orchestrator/test_plugin_scale_runtime.py)
and [test_plugin_discovery_runtime.py](../../tests/orchestrator/test_plugin_discovery_runtime.py).
The platform contract and unsupported capabilities are described in
[PLUGIN_PLATFORM.md](../../PLUGIN_PLATFORM.md).
