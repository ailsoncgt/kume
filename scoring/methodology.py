"""Versioned scoring methodology.

The defaults are pure data. An active `content.MethodologyVersion` row can
override/extend these weights without code changes.
"""

from __future__ import annotations

import copy

DEFAULT_METHODOLOGY = {
    "version": "v1",
    "weights": {
        "nutriscore": {"a": 90, "b": 75, "c": 60, "d": 40, "e": 20},
        "nova_penalty": {"1": 0, "2": 0, "3": 4, "4": 10},
        "additive_penalty": 2,
        "max_additive_penalty": 10,
        "for_you": {
            "avoid_additive_penalty": 25,
            "restriction_penalties": {
                "lactose": 40,
                "lactose_free": 40,
                "gluten_free": 40,
                "vegetarian": 40,
                "vegan": 50,
                "pescatarian": 40,
                "halal": 40,
                "kosher": 40,
                "sulphites": 40,
                "histamine": 25,
                "caffeine": 25,
                "fodmap": 25,
            },
            "goal": {
                "muscle_gain": {
                    "protein_good": 10,
                    "protein_low": 3,
                    "low_protein_penalty": 10,
                    "sugar_high": 15,
                    "high_sugar_penalty": 10,
                },
                "weight_loss": {
                    "protein_good": 8,
                    "protein_bonus": 5,
                    "sugar_high": 10,
                    "high_sugar_penalty": 15,
                    "calories_high": 400,
                    "high_calories_penalty": 15,
                },
                "healthy_eating": {"nova4_penalty": 10},
            },
            "priorities": {
                "protein_good": 10,
                "protein_low": 3,
                "protein_bonus": 5,
                "protein_low_penalty": 5,
                "sugar_high": 10,
                "high_sugar_penalty": 15,
                "salt_high": 1.5,
                "sodium_high": 600,
                "high_sodium_penalty": 15,
                "additive_penalty": 5,
                "max_additive_penalty": 15,
                "nova4_penalty": 10,
                "calories_high": 400,
                "high_calories_penalty": 10,
            },
            "label_thresholds": {"compatible": 70, "moderate": 40},
        },
    },
    "sources": [
        "Open Food Facts (Open Database License) — Nutri-Score, NOVA, aditivos e alérgenos",
        "Metodologia Kume v1",
    ],
}


def _deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def default_methodology() -> dict:
    return copy.deepcopy(DEFAULT_METHODOLOGY)


def get_active_methodology() -> dict:
    try:
        from content.models import MethodologyVersion

        active = MethodologyVersion.objects.filter(is_active=True).first()
    except Exception:
        active = None
    if active is None:
        return default_methodology()
    base = default_methodology()
    weights = _deep_merge(base["weights"], active.weights if isinstance(active.weights, dict) else {})
    return {
        "version": active.version,
        "weights": weights,
        "sources": active.sources if isinstance(active.sources, list) and active.sources else base["sources"],
    }
