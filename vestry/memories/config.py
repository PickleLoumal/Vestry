"""Knowledge maintenance settings and inherited background job limits."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MemoryConfig:
    generate_memories: bool = True
    use_memories: bool = True
    disable_on_external_context: bool = False
    extract_model: str | None = None
    consolidation_model: str | None = None
    max_rollouts_per_startup: int = 2
    max_rollout_age_days: int = 10
    min_rollout_idle_hours: int = 6
    max_raw_memories_for_consolidation: int = 256
    # Logical-job limits survive retries, cancellation and source coalescing.
    max_consolidation_requests: int = 128
    max_extraction_requests: int = 6
    max_job_tokens: int = 20_000_000
    max_job_cost_usd_ticks: int = 10_000_000_000  # $1 admission threshold
    max_request_output_tokens: int = 8192


JOB_LEASE_SECONDS = 3600
JOB_RETRY_DELAY_SECONDS = 3600
JOB_HEARTBEAT_SECONDS = 90
THREAD_SCAN_LIMIT = 5000
DEFAULT_RETRY_REMAINING = 3
DEFAULT_ROLLOUT_TOKEN_LIMIT = 150_000
CONTEXT_WINDOW_PERCENT = 70
SUMMARY_TOKEN_LIMIT = 2500
ROLLOUT_SUMMARY_MAX_BYTES = 9000
CONTEXT_FRAGMENT_MAX_BYTES = 8900
WORKSPACE_DIFF_MAX_BYTES = 4 * 1024 * 1024
