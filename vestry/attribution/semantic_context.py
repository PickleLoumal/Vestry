"""Business dimensions carried by quantities independently of proof addresses.

Changing a currency or cadence does not change an account's classification or
turn a future card charge into a cash payment. Aggregate dimensions describe
the contributing members, rather than assigning one member's type to a total.
"""

QUANTITY_DIMENSIONS = (
    "account_type",
    "position_kind",
    "is_liquid",
    "debt_class",
    "included_in_liquid_assets",
    "payment_effect",
    "transaction_type",
    "entry_kind",
    "source_account_is_system",
    "source_account_system_purpose",
    "destination_account_is_system",
    "destination_account_system_purpose",
    "value_kind",
    "period_state",
    "exclude_from_ei",
    "exclude_from_budget",
    "respect_ei_exclusion",
    "currency_conversion",
    "funding_mode",
    "include_account_balance",
    "cycle_state",
    "is_confirmed",
    "payment_attribution_basis",
    "carry_forward_disabled",
)


def quantity_context(metadata):
    """Select semantic attributes, never source locators or digest metadata."""
    context = {
        name: metadata[name]
        for name in (
            *QUANTITY_DIMENSIONS,
            "member_dimensions",
            "field_origins",
            "scenario_basis",
            "value_state",
        )
        if name in metadata
    }
    if isinstance(metadata.get("period_is_partial"), bool):
        context["period_is_partial"] = metadata["period_is_partial"]
    return context


def _scenario_basis(observations, scenario_id=None):
    """Conditions compose as identities, independently of an output's label."""
    basis = dict.fromkeys(
        condition
        for item in observations
        for condition in (
            item.metadata.get("scenario_basis")
            or ((item.scenario_id,) if item.scenario_id else ())
        )
    )
    if scenario_id:
        basis[scenario_id] = None
    return list(basis)


def derivation_origin(observations, *, scenario_id=None):
    """Computing a value does not turn its scenario inputs into observations."""
    scenario_id = scenario_id or "; ".join(_scenario_basis(observations)) or None
    return {
        "kind": "simulation" if scenario_id else "derived",
        "scenario_id": scenario_id,
    }


def distinct_measure(measures):
    """A shared value can claim only a measure supported by every witness."""
    declared = set(measures)
    if len(declared - {None}) > 1:
        raise ValueError("Distinct value witnesses have conflicting measures")
    return declared.pop() if len(declared) == 1 else None


def combined_period_state(observations):
    """One partial input suffices; complete requires an explicit flag on every input."""
    complete = bool(observations)
    for item in observations:
        partial = (item.metadata or {}).get("period_is_partial")
        if partial is True:
            return True
        if partial is not False:
            complete = False
    return False if complete else None


def aggregate_context(observations, *, scenario_id=None, include_period=True):
    """Carry complete dimension sets through repeated aggregation, including null."""
    contexts = [quantity_context(item.metadata or {}) for item in observations]
    origins = []
    for context in contexts:
        for origin in context.get("field_origins", ()):
            if origin not in origins:
                origins.append(origin)
    dimensions = {}
    for name in QUANTITY_DIMENSIONS:
        if not any(
            name in c or name in c.get("member_dimensions", {}) for c in contexts
        ):
            continue
        values = []
        for context in contexts:
            members = context.get("member_dimensions", {}).get(name)
            for value in members if members is not None else [context.get(name)]:
                if value not in values:
                    values.append(value)
        dimensions[name] = values
    basis = _scenario_basis(observations, scenario_id)
    result = {
        **({"member_dimensions": dimensions} if dimensions else {}),
        **({"field_origins": origins} if origins else {}),
        **({"scenario_basis": basis} if basis else {}),
    }
    if include_period and (period := combined_period_state(observations)) is not None:
        result["period_is_partial"] = period
    return result
