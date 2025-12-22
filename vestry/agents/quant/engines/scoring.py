"""
Scoring Engine: Professional mathematical scoring functions.

Replaces hardcoded linear weighting with:
- Geometric mean for confidence scores (Cobb-Douglas utility form)
- Sigmoid smoothing for liquidity tiering (eliminates hard thresholds)
- Statistical anomaly detection using z-scores
- Burn rate statistics using robust statistical measures

Uses scipy for all mathematical operations - no hand-written formulas.
"""

from __future__ import annotations

import numpy as np
from scipy.special import expit
from scipy.stats import gmean, zscore
from scipy.stats import median_abs_deviation as mad


def calculate_burn_stats(burn_series: list[float]) -> dict[str, float | str]:
    """
    Compute burn rate statistics using scipy/numpy.
    
    Replaces hand-written statistics with professional implementations.
    
    Args:
        burn_series: List of monthly burn values (positive = spending)
        
    Returns:
        Dictionary with mean, median, std, mad, volatility classification
    """
    if not burn_series:
        return {
            "mean": 0.0,
            "median": 0.0,
            "std": 0.0,
            "mad": 0.0,
            "volatility": "Unknown",
        }
    
    arr = np.array(burn_series, dtype=float)
    
    # Use numpy/scipy for all calculations
    mean = float(np.mean(arr))
    median = float(np.median(arr))
    std = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    
    # Median Absolute Deviation - more robust than std for outliers
    mad_value = float(mad(arr)) if len(arr) > 1 else 0.0
    
    # Coefficient of variation for volatility classification
    cv = (std / mean) if mean > 0 else 0.0
    
    # Volatility classification based on CV thresholds
    if cv > 0.5:
        volatility = "Very High"
    elif cv > 0.3:
        volatility = "High"
    elif cv > 0.15:
        volatility = "Moderate"
    else:
        volatility = "Low"
    
    return {
        "mean": round(mean, 2),
        "median": round(median, 2),
        "std": round(std, 2),
        "mad": round(mad_value, 2),
        "volatility": volatility,
    }


def detect_anomalies(
    values: list[float],
    z_threshold: float = 2.5,
    labels: list[str] | None = None,
) -> list[dict[str, str | float]]:
    """
    Detect statistical anomalies using z-score method (scipy).
    
    Replaces hand-written anomaly detection with scipy.stats.zscore.
    
    Args:
        values: List of values to analyze (e.g., monthly expenses)
        z_threshold: Z-score threshold for anomaly detection (default 2.5)
        labels: Optional labels for each value (e.g., period names)
        
    Returns:
        List of anomaly dictionaries with label, value, and zscore
    """
    if len(values) < 3:
        return []
    
    arr = np.array(values, dtype=float)
    
    # Use scipy.stats.zscore for standardization
    z_scores = zscore(arr, nan_policy='omit')
    
    anomalies = []
    for i, (val, z) in enumerate(zip(values, z_scores)):
        if np.isnan(z):
            continue
        if abs(z) > z_threshold:
            label = labels[i] if labels and i < len(labels) else f"index_{i}"
            anomalies.append({
                "label": label,
                "value": round(val, 2),
                "zscore": round(float(z), 2),
            })
    
    return anomalies


def calculate_profile_confidence(scores: dict[str, float]) -> float:
    """
    Calculate financial profile confidence using geometric mean + penalty.

    Replaces linear weighting (0.3 * x + 0.3 * y + 0.4 * z) with:
    - Geometric mean: Any score = 0 → total ≈ 0 (weakest link principle)
    - Penalty factor: Lowest score < 0.3 → significant reduction

    Mathematical basis: Cobb-Douglas utility function form

    Args:
        scores: Dictionary of dimension scores (0-1 range)

    Returns:
        Confidence score (0-1)

    Example:
        >>> scores = {"liquidity": 0.8, "debt": 0.7, "operational": 0.9}
        >>> calculate_profile_confidence(scores)
        0.79...
    """
    if not scores:
        return 0.0

    values = list(scores.values())
    if not values:
        return 0.0

    # Protect against zero values (geometric mean requires positive)
    positive_values = [max(v, 0.01) for v in values]
    geometric_mean = float(gmean(positive_values))

    # Penalty factor: Weakest link effect
    # If any dimension < 0.3, significantly reduce total score
    min_score = min(values)
    penalty = 1.0 if min_score >= 0.3 else min_score / 0.3

    return geometric_mean * penalty


def liquidity_score_sigmoid(
    months: float, center: float = 12.0, steepness: float = 0.2
) -> float:
    """
    Convert liquidity coverage months to continuous score using Sigmoid.

    Replaces hard thresholds (if months >= 24, if months >= 12, etc.) with
    smooth S-curve mapping.

    Args:
        months: Liquidity coverage in months
        center: Center point (12 months = 0.5 score)
        steepness: Steepness parameter (higher = sharper transition)

    Returns:
        Score (0-1)

    Examples:
        >>> liquidity_score_sigmoid(6)  # ≈ 0.27
        >>> liquidity_score_sigmoid(12)  # = 0.50
        >>> liquidity_score_sigmoid(24)  # ≈ 0.88
    """
    if months < 0:
        return 0.0

    return float(expit(steepness * (months - center)))


def liquidity_tier_from_score(score: float) -> str:
    """
    Map continuous liquidity score to tier label.

    Args:
        score: Continuous score (0-1)

    Returns:
        Tier label: Exceptional_Liquidity, High_Liquidity, etc.
    """
    if score >= 0.85:
        return "Exceptional_Liquidity"
    if score >= 0.65:
        return "High_Liquidity"
    if score >= 0.45:
        return "Adequate_Liquidity"
    if score >= 0.25:
        return "Low_Liquidity"
    return "Critical_Liquidity"


def normalize_net_worth(net_worth: float, reference_point: float = 1000000.0) -> float:
    """
    Normalize net worth using log-sigmoid transformation.

    Replaces hard threshold (min(net_worth / 1000000, 1)) with
    marginal utility-aware normalization.

    Args:
        net_worth: Net worth amount
        reference_point: Reference point (default 1M)

    Returns:
        Normalized score (0-1)

    Example:
        >>> normalize_net_worth(100000)  # ≈ 0.3
        >>> normalize_net_worth(1000000)  # ≈ 0.5
        >>> normalize_net_worth(10000000)  # ≈ 1.0
    """
    if net_worth <= 0:
        return 0.0

    # Sigmoid: S(x) = 1 / (1 + e^(-k*(x - x0)))
    k = 1.0 / reference_point  # Steepness
    x0 = reference_point  # Center point

    return float(expit(k * (net_worth - x0)))


class ScoringEngine:
    """
    Scoring engine: All scoring and statistical analysis operations.
    
    This is the ONLY place where scoring calculations should occur.
    All methods delegate to scipy/numpy for mathematical operations.
    """

    @staticmethod
    def calculate_burn_stats(burn_series: list[float]) -> dict[str, float | str]:
        """Compute burn rate statistics. See calculate_burn_stats function."""
        return calculate_burn_stats(burn_series)

    @staticmethod
    def detect_anomalies(
        values: list[float],
        z_threshold: float = 2.5,
        labels: list[str] | None = None,
    ) -> list[dict[str, str | float]]:
        """Detect statistical anomalies. See detect_anomalies function."""
        return detect_anomalies(values, z_threshold, labels)

    @staticmethod
    def calculate_profile_confidence(scores: dict[str, float]) -> float:
        """Calculate confidence using geometric mean. See calculate_profile_confidence."""
        return calculate_profile_confidence(scores)

    @staticmethod
    def liquidity_score_sigmoid(
        months: float, center: float = 12.0, steepness: float = 0.2
    ) -> float:
        """Convert months to score using Sigmoid. See liquidity_score_sigmoid."""
        return liquidity_score_sigmoid(months, center, steepness)

    @staticmethod
    def liquidity_tier_from_score(score: float) -> str:
        """Map score to tier label. See liquidity_tier_from_score."""
        return liquidity_tier_from_score(score)

    @staticmethod
    def normalize_net_worth(
        net_worth: float, reference_point: float = 1000000.0
    ) -> float:
        """Normalize net worth using log-sigmoid. See normalize_net_worth."""
        return normalize_net_worth(net_worth, reference_point)

