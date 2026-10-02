"""Memory V2 parameters from openai/codex@1cc7e236 (config and memories/write)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MemoryConfig:
    generate_memories: bool = True
    use_memories: bool = True
    dedicated_tools: bool = False
    disable_on_external_context: bool = False
    extract_model: str | None = None
    consolidation_model: str | None = None
    max_rollouts_per_startup: int = 2
    max_rollout_age_days: int = 10
    min_rollout_idle_hours: int = 6
    max_raw_memories_for_consolidation: int = 256
    max_unused_days: int = 30
    min_rate_limit_remaining_percent: int = 25


CONCURRENCY_LIMIT = 8
JOB_LEASE_SECONDS = 3600
JOB_RETRY_DELAY_SECONDS = 3600
JOB_HEARTBEAT_SECONDS = 90
THREAD_SCAN_LIMIT = 5000
PRUNE_BATCH_SIZE = 200
DEFAULT_RETRY_REMAINING = 3
PHASE2_SUCCESS_COOLDOWN_SECONDS = 6 * 3600
DEFAULT_ROLLOUT_TOKEN_LIMIT = 150_000
CONTEXT_WINDOW_PERCENT = 70
SUMMARY_TOKEN_LIMIT = 2500
ROLLOUT_SUMMARY_MAX_BYTES = 9000
CONTEXT_FRAGMENT_MAX_BYTES = 8900
WORKSPACE_DIFF_MAX_BYTES = 4 * 1024 * 1024
EXTENSION_RETENTION_DAYS = 7
