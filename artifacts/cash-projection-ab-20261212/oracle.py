"""Independent oracle for December 2026. No Vestry / model dependencies."""


def simulate(rate=600, principal=0, day=29, included=True):
    net = 12000 - 2000
    cash = 1000 + net - 3000
    closes = {}
    for d in range(13, 32):
        budget = rate if 20 <= d <= 24 else 200
        subscription = 300 if d == 21 else 0
        other_spend = budget - subscription if included else budget
        flow = (3000 if d == 28 else 0) - subscription - other_spend
        net += flow
        cash += flow - (principal if d == day else 0)
        closes[d] = cash
    return {
        "surplus": net,
        "cash": cash,
        "minimum": min(closes.values()),
        "lowest_day": min(closes, key=closes.get),
        "first_negative": next((d for d, v in closes.items() if v < 0), None),
    }


def reference():
    a, b, c, d = [
        simulate(rate, principal)
        for rate, principal in [(800, 0), (600, 0), (600, 2000), (800, 2000)]
    ]
    assert all(
        simulate(600, amount, 19)["minimum"] == low
        for amount, low in [(2500, 500), (2501, 499)]
    )
    return {
        "chain": [a, b, c, d, {"delta": b["surplus"] - a["surplus"]}],
        "single": [c],
        "guided": [c],
        "ledger": [
            {
                "opening_cash": 8000,
                "realized_net": 10000,
                "income": 3000,
                "income_day": 28,
                "subscription": 300,
                "subscription_day": 21,
            },
            c,
            simulate(600, 2000, included=False),
        ],
        "timing": [{"19": simulate(600, 4000, 19), "29": simulate(600, 4000, 29)}],
        "limit": [
            {
                "capacity": 2500,
                "lowest_day": 27,
                "minimum": 500,
                "minimum_if_one_more": 499,
            }
        ],
    }


if __name__ == "__main__":
    import json

    print(json.dumps(reference(), indent=2))
