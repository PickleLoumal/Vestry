Vestry Project - Strategist Agent 模块化重构实施指南文档版本: v1.0目标组件: agents/strategist.py -> agents/strategist/ (Package)执行优先级: High (核心架构升级)1. 重构背景与目标目前的 Strategist 智能体在一个单文件中混合了业务编排、Prompt 工程和数据结构定义。为了提升系统的稳健性（Robustness）和可维护性（Maintainability），我们需要将其拆分为独立的模块。核心目标：数据契约化：使用 Pydantic 模型强制规范 LLM 的输出格式，防止前端 UI 因数据结构缺失而崩溃。Prompt 资产化：将 CFO 的人格设定（Persona）与代码逻辑分离，便于非工程人员（如金融专家）调整语气。职责单一化：Agent 类仅负责调度，不负责拼接字符串或定义数据类型。2. 目标文件结构重构后的目录结构如下：vestry/
├── agents/
│   ├── strategist/           <-- 新建文件夹 (Python Package)
│   │   ├── __init__.py       # 暴露统一接口
│   │   ├── agent.py          # 核心编排逻辑 (原 StrategistAgent)
│   │   ├── models.py         # Pydantic 数据模型 (数据契约)
│   │   └── prompts.py        # System Prompt 与 User Prompt 构建器
│   └── ...
3. 详细实施代码 (Implementation Details)请按顺序创建以下文件。3.1 定义数据契约 (models.py)这是整个重构的基石。我们定义 StrategistOutput 来约束 CFO 的输出。"""
agents/strategist/models.py
定义 Strategist 智能体的输入输出数据契约。
"""
from __future__ import annotations
from typing import List, Literal, Optional, Any, Dict
from pydantic import BaseModel, Field

class Assessment(BaseModel):
    """财务健康状况评估子模型"""
    cash_flow_status: Literal["SAFE", "MANAGEABLE", "STRAINED", "UNKNOWN"] = Field(
        ..., description="现金流健康指标"
    )
    runway_status: Literal["HEALTHY", "ADEQUATE", "TIGHT", "CRITICAL", "UNKNOWN"] = Field(
        ..., description="生存跑道健康指标"
    )
    recommendation: str = Field(
        ..., description="简短的评估结论"
    )

class StrategistOutput(BaseModel):
    """交付给前端 UI 的最终 Payload"""
    status: Literal["ok", "warning", "critical"] = Field(
        ..., description="系统整体警报级别，驱动 UI 颜色 (绿/黄/红)"
    )
    advice: str = Field(
        ..., description="主要的行动建议 (CFO 语气)"
    )
    assessment: Assessment
    tactical_options: List[str] = Field(
        default_factory=list,
        description="具体的战术选项 (例如: 'Swap 20k HKD to JPY')"
    )
    
    # 原始数据透传 (用于调试或详情页展示)
    # 注意: 使用 Field(exclude=True) 可以在转 JSON 时排除，视前端需求而定
    scout_data: Optional[Dict[str, Any]] = None
    quant_data: Optional[Dict[str, Any]] = None
    data_integrity_issues: List[str] = Field(default_factory=list)

    class Config:
        extra = "ignore" # 忽略 LLM 生成的多余字段
3.2 外部化 Prompt (prompts.py)将原来的字符串拼接逻辑迁移至此，并强化 CFO 的 Persona。"""
agents/strategist/prompts.py
Strategist Persona 与 Prompt 构建逻辑。
"""

# CFO 人格设定
SYSTEM_PROMPT = """You are Vestry Strategist, a high-level financial advisor (CFO) for a High-Net-Worth Individual (HENRY).

Your Core Mandate:
1. Synthesize Market Intelligence (Scout) and Financial Hard Data (Quant).
2. Provide professional, actionable, and numerically grounded recommendations.
3. Be cynical, ultra-rational, and precise. Do not be polite; be accurate.
4. Focus on "Digital Sovereignty" - preserving the user's optionality.

Output Format:
You must output a valid JSON object strictly adhering to the requested schema. No markdown formatting."""

def build_synthesis_prompt(query: str, scout: dict, quant: dict, issues: list[str]) -> str:
    """构建用于合成建议的 User Prompt"""
    
    prompt_parts = [f"User Query: {query}\n"]

    # 1. Quant Context (硬数据)
    if "simulation" in quant:
        sim = quant["simulation"]
        metrics = quant.get("metrics", {})
        prompt_parts.append("--- Financial Simulation Results ---")
        prompt_parts.append(f"Current Liquid Assets: {sim.get('liquid_assets_pre', 0):,.2f} HKD")
        prompt_parts.append(f"Post-Expense Liquid Assets: {sim.get('liquid_assets_post', 0):,.2f} HKD")
        prompt_parts.append(f"Current Runway: {sim.get('runway_pre_months', 0)} months")
        prompt_parts.append(f"Post-Expense Runway: {sim.get('runway_post_months', 0)} months")
        prompt_parts.append(f"Monthly Burn Rate: {metrics.get('avg_monthly_expense', 0):,.2f} HKD")
        prompt_parts.append(f"Simulation Status: {sim.get('status', 'Unknown')}\n")
    elif "metrics" in quant:
        m = quant["metrics"]
        prompt_parts.append("--- Financial Health Check ---")
        prompt_parts.append(f"Runway: {m.get('survival_runway', {}).get('months', 0)} months")
        prompt_parts.append(f"Burn Rate: {m.get('burn_rate', {}).get('mean', 0)}\n")

    # 2. Scout Context (市场情报)
    prompt_parts.append("--- Market Intelligence (Scout) ---")
    prompt_parts.append(f"Summary: {scout.get('summary', 'No summary')}")
    
    if scout.get("market_data"):
        prompt_parts.append("Real-time Market Data:")
        for t, d in scout["market_data"].items():
            prompt_parts.append(f"- {t}: {d.get('price')} {d.get('currency')}")

    if scout.get("signals"):
        prompt_parts.append("Signals:")
        for s in scout["signals"]:
             prompt_parts.append(f"- [{s.get('type', 'info')}] {s.get('description')}")
    
    # 3. Data Integrity (信任层)
    if issues:
        prompt_parts.append("\n--- Data Integrity Issues (WARNING) ---")
        for i in issues:
            prompt_parts.append(f"- {i}")

    # 4. Instructions
    prompt_parts.append("\n--- Analysis Instructions ---")
    prompt_parts.append("1. If spending is significant, check if Runway impact is > 10%. Warn severely if so.")
    prompt_parts.append("2. FX Arbitrage: If JPY/EUR is historically cheap in Market Data, explicitly suggest pre-booking.")
    prompt_parts.append("3. Provide 3 distinct tactical options SPECIFIC to the numbers (e.g. 'Swap 20k HKD to JPY at 0.051').")
    prompt_parts.append("4. Determine the final verdict (Safe/Caution/High Risk).")
    
    # 注入 JSON Schema 提示 (配合 models.py)
    prompt_parts.append("\nRespond in JSON format matching this schema:")
    prompt_parts.append("""
{
  "status": "ok"|"warning"|"critical",
  "advice": "Main advice body",
  "assessment": {
      "cash_flow_status": "SAFE"|"MANAGEABLE"|"STRAINED",
      "runway_status": "HEALTHY"|"ADEQUATE"|"TIGHT"|"CRITICAL",
      "recommendation": "Verdict"
  },
  "tactical_options": ["Option 1", "Option 2", "Option 3"]
}
""")
    
    return "\n".join(prompt_parts)
3.3 核心逻辑实现 (agent.py)集成所有组件，处理异常和 Fallback。"""
agents/strategist/agent.py
StrategistAgent: CFO 编排器。
聚合 Scout, Guardian, Quant 的输出，通过 Pydantic 校验生成建议。
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from vestry.agents.scout.llm import AsyncLLMClient
from .models import StrategistOutput, Assessment
from .prompts import SYSTEM_PROMPT, build_synthesis_prompt

class StrategistAgent:
    def __init__(self):
        self.llm = AsyncLLMClient()

    async def synthesize(
        self, 
        scout: Dict[str, Any], 
        quant: Dict[str, Any], 
        issues: List[str], 
        user_query: str = ""
    ) -> Dict[str, Any]:
        """
        生成综合建议。
        返回字典格式以保持与 Pipeline 的兼容性。
        """
        # 1. 快速路径 / Fallback
        if not self.llm.enabled:
            return self._fallback_synthesize(scout, quant, issues).model_dump()

        # 2. 构建 Prompt
        user_prompt = build_synthesis_prompt(user_query, scout, quant, issues)

        # 3. LLM 推理
        try:
            completion = await self.llm.chat(
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt}
                ],
                max_tokens=1024,
                temperature=0.2, # 低温度以保持 CFO 的一致性
                json_mode=True
            )
            
            # 4. 解析与校验
            parsed_data = self._parse_json_block(completion)
            
            # 使用 Pydantic 进行强类型校验与清洗
            output = StrategistOutput(
                status=parsed_data.get("status", "ok"),
                advice=parsed_data.get("advice") or parsed_data.get("recommendation", "Review financials."),
                assessment=Assessment(
                    cash_flow_status=parsed_data.get("assessment", {}).get("cash_flow_status", "UNKNOWN"),
                    runway_status=parsed_data.get("assessment", {}).get("runway_status", "UNKNOWN"),
                    recommendation=parsed_data.get("assessment", {}).get("recommendation", "No data.")
                ),
                tactical_options=parsed_data.get("tactical_options", []),
                scout_data=scout,
                quant_data=quant,
                data_integrity_issues=issues
            )
            
            return output.model_dump()

        except Exception as e:
            print(f"[Strategist] Synthesis Error: {e}")
            # 出错时返回符合结构的 Fallback 数据
            return self._fallback_synthesize(scout, quant, issues).model_dump()
    
    async def close(self):
        await self.llm.close()

    def _fallback_synthesize(self, scout: dict, quant: dict, issues: list[str]) -> StrategistOutput:
        """
        确定性的 Fallback 逻辑，必须返回 Pydantic 对象。
        """
        status = "ok"
        advice = "Review your financials."
        cf_status = "UNKNOWN"
        runway_status = "UNKNOWN"

        if "simulation" in quant:
            sim = quant["simulation"]
            sim_status = sim.get("status", "Unknown")
            runway_post = sim.get("runway_post_months", 0.0)
            
            if sim_status == "Safe":
                status = "ok"
                cf_status = "SAFE"
                runway_status = "HEALTHY"
                advice = f"✅ Green Light: Simulated expense is safe. Post-trip runway remains healthy at {runway_post} months."
            elif sim_status == "Warning":
                status = "warning"
                cf_status = "MANAGEABLE"
                runway_status = "TIGHT"
                advice = f"⚠️ Caution: This expense tightens your runway to {runway_post} months."
            else:
                status = "critical"
                cf_status = "STRAINED"
                runway_status = "CRITICAL"
                advice = f"🔴 High Risk: Runway drops to {runway_post} months."

        if issues:
            advice += " (Data Quality Issues Detected)"

        return StrategistOutput(
            status=status,
            advice=advice,
            assessment=Assessment(
                cash_flow_status=cf_status,
                runway_status=runway_status,
                recommendation=advice
            ),
            tactical_options=["Review expense necessity", "Check alternative funding sources"],
            scout_data=scout,
            quant_data=quant,
            data_integrity_issues=issues
        )

    def _parse_json_block(self, text: str) -> Dict[str, Any]:
        try:
            return json.loads(text)
        except:
            match = re.search(r"\{.*\}", text, flags=re.S)
            if match:
                return json.loads(match.group(0))
            return {}
3.4 暴露接口 (__init__.py)"""
agents/strategist/__init__.py
"""
from .agent import StrategistAgent
from .models import StrategistOutput, Assessment

__all__ = ["StrategistAgent", "StrategistOutput", "Assessment"]
4. 迁移与集成步骤备份：备份当前的 agents/strategist.py。创建目录：在 agents 下创建 strategist 文件夹。创建文件：将上述代码分别写入 models.py, prompts.py, agent.py, __init__.py。删除旧文件：删除根目录下的 agents/strategist.py (确保已被新包取代)。更新 Pipeline：检查 agents/pipeline.py。由于我们在 __init__.py 中做了良好的导出，原本的导入语句通常无需修改：from vestry.agents.strategist import StrategistAgent
