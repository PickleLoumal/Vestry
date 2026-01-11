"""
Quant Agent Test Script
用于验证 '精算师' 智能体是否能正确连接 Firefly、计算指标并生成风控报告。
"""

import argparse
import asyncio
import json
import os
import sys

# 确保能找到 vestry 包
sys.path.append(os.getcwd())

from vestry.agents.quant.agent import QuantAgent


def print_section(title: str) -> None:
    """Print a formatted section header."""
    print(f"\n{'=' * 70}")
    print(f"  {title}")
    print(f"{'=' * 70}")


def print_metric(label: str, value: str, icon: str = "📊") -> None:
    """Print a formatted metric line."""
    print(f"{icon} {label:<30} {value}")


def format_currency(amount: float, currency: str = "") -> str:
    """Format currency with thousands separator."""
    if currency:
        return f"{amount:,.2f} {currency}"
    return f"{amount:,.2f}"


async def main():
    parser = argparse.ArgumentParser(description="Quant Agent Deep Scan Test")
    parser.add_argument(
        "--limit", type=int, default=500, help="Transaction fetch limit per page"
    )
    parser.add_argument(
        "--max-pages", type=int, default=10, help="Maximum pages to fetch"
    )
    parser.add_argument(
        "--cash-flow-months",
        type=int,
        default=12,
        help="Months of cash flow to analyze",
    )
    parser.add_argument(
        "--shock-income-drop",
        type=float,
        default=0.2,
        help="Income drop % for shock test (0-1)",
    )
    parser.add_argument(
        "--shock-expense-increase",
        type=float,
        default=0.15,
        help="Expense increase % for shock test (0-1)",
    )
    parser.add_argument(
        "--full-json", action="store_true", help="Print full JSON report"
    )
    parser.add_argument("--save-report", type=str, help="Save report to JSON file")
    args = parser.parse_args()

    print_section("🔍 环境配置检查")
    try:
        # Load environment variables from config files
        from dotenv import load_dotenv

        config_files = [
            "config/.env.local",
            "config/firefly-headless.env",
        ]
        for config_file in config_files:
            if os.path.exists(config_file):
                load_dotenv(config_file)

        url = os.getenv("FIREFLY_API_URL")
        token = os.getenv("FIREFLY_API_TOKEN")

        if url and token:
            print(f"✅ Firefly API URL: {url}")
            print(f"✅ API Token: {'*' * 20}{token[-4:] if len(token) > 4 else '****'}")
        else:
            print("⚠️  警告: 未检测到完整的 Firefly 配置")
            print(
                "    请确保 config/.env.local 或 config/firefly-headless.env 包含必要配置"
            )
    except Exception as e:
        print(f"❌ 环境加载失败: {e}")
        sys.exit(1)

    print_section("🤖 初始化 QuantAgent")
    print(f"   • Transaction Limit: {args.limit} per page")
    print(f"   • Max Pages: {args.max_pages}")
    print(f"   • Cash Flow Window: {args.cash_flow_months} months")
    agent = QuantAgent(limit=args.limit, max_pages=args.max_pages)

    print_section("🚀 执行 Deep Scan")
    print("   ↳ 1. 从 Firefly 拉取数据并清洗 (Beancount)")
    print("   ↳ 2. 执行 BQL 查询 (支出/收入分类)")
    print("   ↳ 3. 计算月度现金流与燃烧率 (Burn Rate)")
    print("   ↳ 4. 运行压力测试模拟 (Shock Simulation)")

    try:
        report = await agent.perform_deep_scan(
            cash_flow_months=args.cash_flow_months,
            shock_income_drop_pct=args.shock_income_drop,
            shock_expense_increase_pct=args.shock_expense_increase,
        )

        print_section("✅ 扫描完成 - 核心指标")

        metrics = report.get("metrics", {})
        meta = report.get("meta", {})

        # Transaction count
        tx_count = meta.get("transactions_analyzed", 0)
        print_metric("交易总数", str(tx_count), "📈")

        # Burn rate
        burn = metrics.get("burn_rate", {})
        burn_mean = burn.get("mean", 0)
        burn_std = burn.get("std", 0)
        burn_vol = burn.get("volatility", "Unknown")
        print_metric("月度燃烧率 (均值)", format_currency(burn_mean), "🔥")
        print_metric("燃烧率波动性", f"{burn_vol} (σ={burn_std:.2f})", "📊")

        # Runway
        runway = metrics.get("survival_runway", {})
        runway_months = runway.get("months", 0)
        runway_status = runway.get("status", "Unknown")
        runway_scenario = runway.get("scenario", "")
        net_flow = runway.get("net_flow", 0)

        if runway_months == float("inf"):
            status_icon = "🟢"
            runway_display = "∞ (无限)"
        else:
            status_icon = (
                "🟢"
                if runway_status in ["Healthy", "Safe"]
                else ("🟡" if runway_status == "Warning" else "🔴")
            )
            runway_display = f"{runway_months:.1f} 个月"

        print_metric(
            "生存跑道", f"{runway_display} {status_icon} ({runway_status})", "✈️"
        )
        print_metric("月度净现金流", format_currency(net_flow), "💵")

        # Shock test
        shock = metrics.get("shock_case", {})
        baseline_net = shock.get("baseline_net", 0)
        shock_net = shock.get("shock_net", 0)
        shock_burn = shock.get("shock_burn", 0)
        shock_income = shock.get("shock_income", 0)
        shock_expense = shock.get("shock_expense", 0)

        print_metric("压力测试 - 基准净值", format_currency(baseline_net), "⚡️")
        print_metric("压力测试 - 冲击净值", format_currency(shock_net), "⚡️")
        if shock_burn > 0:
            print_metric("压力测试 - 燃烧率", format_currency(shock_burn), "⚠️")

        # Top expenses
        print_section("💸 Top 5 支出分类")
        top_expenses = metrics.get("top_expenses", [])
        for i, (acct, amt) in enumerate(top_expenses[:5], 1):
            print(f"   {i}. {acct:<40} {amt}")

        # Income summary
        print_section("💰 收入概览")
        income_summary = metrics.get("income_summary", [])
        if income_summary:
            for acct, amt in income_summary[:5]:
                print(f"   • {acct:<40} {amt}")
        else:
            print("   (无收入数据)")

        # Cash flow trend
        print_section("📊 现金流趋势 (最近6个月)")
        cash_flow = metrics.get("cash_flow", [])
        for cf in cash_flow[-6:]:
            period = cf.get("period", "")
            income = cf.get("income", 0)
            expense = cf.get("expense", 0)
            net = cf.get("net", 0)
            net_icon = "🟢" if net > 0 else "🔴"
            print(
                f"   {period}  收入: {income:>10,.0f}  支出: {expense:>10,.0f}  净值: {net:>10,.0f} {net_icon}"
            )

        # Save report if requested
        if args.save_report:
            with open(args.save_report, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2, ensure_ascii=False)
            print_section("💾 报告已保存")
            print(f"   文件: {args.save_report}")

        # Full JSON output
        # Anomaly detection
        print_section("🚨 异常检测")
        anomalies = metrics.get("anomalies", {})
        spikes = anomalies.get("monthly_expense_spikes", [])
        dupes = anomalies.get("duplicate_transactions", [])
        print(f"   月度支出异常 (3σ): {len(spikes)}")
        for a in spikes[:5]:
            print(f"   • {a}")
        print(f"   重复交易疑似: {len(dupes)}")
        for d in dupes[:5]:
            print(f"   • {d}")

        if args.full_json:
            print_section("📄 完整 JSON 报告")
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print_section("📄 JSON 报告预览")
            preview = json.dumps(report, indent=2, ensure_ascii=False)
            print(preview[:800] + "\n... (使用 --full-json 查看完整报告)")

    except Exception as e:
        print_section("❌ 测试失败")
        print(f"错误: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
