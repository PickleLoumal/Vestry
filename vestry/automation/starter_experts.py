# ruff: noqa: E501, RUF001
"""Built-in Automation definitions provisioned for newly created users."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from vestry.automation.triggers import schedule_trigger

_STARTER_EXPERT_NAMESPACE = UUID("34ba6654-15e8-4da8-b355-c497e4a56db4")


@dataclass(frozen=True, slots=True)
class StarterExpertDefinition:
    key: str
    name: str
    instruction: str
    cron_expression: str
    model_mode: str
    skill_ids: tuple[str, ...]
    enabled_tool_names: tuple[str, ...]

    def automation_id(self, *, user_id: str) -> UUID:
        return uuid5(_STARTER_EXPERT_NAMESPACE, f"{user_id.strip()}:{self.key}")

    def triggers(self, *, timezone_name: str) -> dict[str, Any]:
        return schedule_trigger(
            {
                "kind": "cron",
                "expression": self.cron_expression,
                "timezone": timezone_name,
            }
        )

    def execution_config(self) -> dict[str, Any]:
        return {
            "options": {"mode": self.model_mode},
            "skill_ids": list(self.skill_ids),
            "web_search": False,
            "enabled_tool_names": list(self.enabled_tool_names),
        }


STARTER_EXPERTS: tuple[StarterExpertDefinition, ...] = (
    StarterExpertDefinition(
        key="dream-profile-update-v1",
        name="Dream profile consolidation",
        instruction="""定期整理和巩固我的 Dream Profile：合并重复记忆、更新过时信息，并保持长期用户画像准确、一致。只根据已有资料进行整理；没有充分依据时保留原内容，不要猜测或补写私人事实。

完成后仅简要说明本次是否产生更新，不要复述原始交易、聊天记录或其他私人证据。

## 输出格式

- 状态：已更新 / 无需更新
- 变更摘要：用 1–3 条简短要点说明本次整理结果
- Profile revision：说明是否创建了新的版本

## Dream Profile 模板

请按照以下 Markdown 结构维护 Dream 页面中的完整画像文档。保留仍然准确的内容，只修改有充分依据的部分。

## Cashflow Profile

## Spending Pattern

## Risk/Constraint Profile

## Goals & Upcoming Events

## Evidence Boundary""",
        cron_expression="0 8 * * *",
        model_mode="deepseek-v4-flash-vision-exp-effort-high",
        skill_ids=("dream-profile",),
        enabled_tool_names=(
            "dream_profile_commit",
            "dream_profile_snapshot_read",
        ),
    ),
    StarterExpertDefinition(
        key="weekly-cfo-monitor-v1",
        name="CFO 每周财务监控",
        instruction="""每周为我生成一份专业、简洁的中文 CFO 消费总结。请基于最新的本周支出、每日消费趋势、当月预算执行情况、近期较大交易，以及当前资产负债与流动资产数据进行分析。

重点说明：

- 资产负债快照：净资产、流动资产，以及现金可支撑时间的简要判断。
- 本周支出穿透：本周总支出、按类别拆分的金额与占比表格，以及每日趋势中的异常或变化。
- 预算执行进度：当月预算使用率、正常与超支类别，并在当前消耗速度过快时给出明确预警。
- 大额交易提醒：列出本周值得关注的大额或异常交易。
- 下周行动建议：根据数据给出 2–3 条具体、可执行的建议。

保持专业但简洁；适合时使用表格；不要加入免责声明或套话。""",
        cron_expression="0 20 * * 0",
        model_mode="deepseek-v4-pro-effort-high",
        skill_ids=("pf-finance-manager", "pf-personal-finance-coach"),
        enabled_tool_names=(
            "budget_analyze_execution",
            "ledger_transactions_query",
            "quant_get_balance",
            "quant_get_expenses",
        ),
    ),
)


__all__ = ["STARTER_EXPERTS", "StarterExpertDefinition"]
