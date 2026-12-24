"""Pure Perfis v1 engine (no Django imports).

Input: canonical answers (validated by `profiles.validators`) and optional
`chosen_profile`. Output: the public result contract returned by
POST /core/onboarding/profile-preview/ and persisted as a snapshot.
"""

from __future__ import annotations

from profiles import catalog as C


def _fmt_points(units: int):
    value = units / C.UNIT
    if float(value).is_integer():
        return int(value)
    return round(value, 2)


def _profile_name(profile_id: str, lang: str) -> str:
    return C.pick(C.PROFILES[profile_id]["name"], lang)


def _join_and(items: list[str], lang: str) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}" if lang == "en" else f"{items[0]} e {items[1]}"
    head = ", ".join(items[:-1])
    connector = " and " if lang == "en" else " e "
    return f"{head}{connector}{items[-1]}"


def _join_or(items: list[str], lang: str) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    head = ", ".join(items[:-1])
    connector = " or " if lang == "en" else " ou "
    return f"{head}{connector}{items[-1]}"


def _join_comma_and(items: list[str], lang: str) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + (" and " if lang == "en" else " e ") + items[-1]


def _version_label(version: str, lang: str) -> str:
    suffix = version.split("-", 1)[1] if "-" in version else version
    if lang == "en":
        return f"Profiles {suffix}"
    return f"Perfis {suffix}"


def _restriction_items(answers: dict) -> list[dict]:
    restrictions = answers.get("restrictions")
    if not isinstance(restrictions, dict) or restrictions.get("none"):
        return []
    items = []
    for group in C.RESTRICTION_GROUPS:
        for code in restrictions.get(group) or []:
            items.append({"group": group, "code": code})
    return items


def _p1_leader(p1_units: dict) -> str:
    if sum(p1_units.values()) == 0:
        return "transformer"
    return max(C.PROFILE_IDS, key=lambda profile_id: (p1_units[profile_id], -C.PROFILE_ORDER[profile_id]))


def _resolve_behavior_target(behavior: str, p1_leader: str) -> str:
    target = C.BEHAVIORS[behavior]["profile"]
    return p1_leader if target == "p1_leader" else target


def _ranking(units: dict, p1_units: dict) -> list[str]:
    return sorted(
        C.PROFILE_IDS,
        key=lambda profile_id: (-units[profile_id], -p1_units[profile_id], C.PROFILE_ORDER[profile_id]),
    )


def _composition(ranking: list[str], units: dict, total_units: int) -> list[dict]:
    if total_units <= 0:
        return [{"profile": profile_id, "points": _fmt_points(0), "percent": 0} for profile_id in ranking]
    floors: dict[str, int] = {}
    remainders: dict[str, int] = {}
    for profile_id in C.PROFILE_IDS:
        numerator = units[profile_id] * 100
        floors[profile_id] = numerator // total_units
        remainders[profile_id] = numerator - floors[profile_id] * total_units
    missing = 100 - sum(floors.values())
    rank_index = {profile_id: index for index, profile_id in enumerate(ranking)}
    by_remainder = sorted(ranking, key=lambda profile_id: (-remainders[profile_id], rank_index[profile_id]))
    for profile_id in by_remainder[:max(0, missing)]:
        floors[profile_id] += 1
    return [
        {"profile": profile_id, "points": _fmt_points(units[profile_id]), "percent": floors[profile_id]}
        for profile_id in ranking
    ]


def _build_highlight_candidates(
    answers: dict,
    *,
    lang: str,
    p1_leader: str,
    goal_share: int,
    priority_share: int,
) -> list[dict]:
    candidates: list[dict] = []
    goals = C.normalized_goals(answers.get("goals") or [])
    for index, goal in enumerate(goals):
        info = C.GOALS[goal]
        candidates.append(
            {
                "id": f"goals:{goal}",
                "question": "goals",
                "answer": goal,
                "text": C.pick(info["highlight"], lang),
                "theme": info.get("theme"),
                "units": goal_share,
                "target": info["profile"],
                "cat_rank": 0,
                "index": C.GOAL_ORDER.index(goal),
            }
        )
    behavior = answers.get("behavior")
    if behavior:
        info = C.BEHAVIORS[behavior]
        if info.get("highlight"):
            candidates.append(
                {
                    "id": f"behavior:{behavior}",
                    "question": "behavior",
                    "answer": behavior,
                    "text": C.pick(info["highlight"], lang),
                    "theme": None,
                    "units": C.BEHAVIOR_POINTS,
                    "target": _resolve_behavior_target(behavior, p1_leader),
                    "cat_rank": 2,
                    "index": C.BEHAVIOR_ORDER.index(behavior),
                }
            )
    priorities = C.normalized_priorities(answers.get("priorities") or [])
    for priority in priorities:
        info = C.PRIORITIES[priority]
        candidates.append(
            {
                "id": f"priorities:{priority}",
                "question": "priorities",
                "answer": priority,
                "text": C.pick(info["highlight"], lang),
                "theme": info.get("theme"),
                "units": priority_share,
                "target": info["profile"],
                "cat_rank": 3,
                "index": C.PRIORITY_ORDER.index(priority),
            }
        )
    context = answers.get("context")
    if context:
        info = C.CONTEXTS[context]
        if info.get("highlight") and info["units"] > 0:
            candidates.append(
                {
                    "id": f"context:{context}",
                    "question": "context",
                    "answer": context,
                    "text": C.pick(info["highlight"], lang),
                    "theme": None,
                    "units": info["units"],
                    "target": "protector",
                    "cat_rank": 1,
                    "index": C.CONTEXT_ORDER.index(context),
                }
            )
    return candidates


def _compute_highlights(
    answers: dict,
    *,
    primary: str,
    secondary: str | None,
    lang: str,
    p1_leader: str,
    goal_share: int,
    priority_share: int,
) -> list[dict]:
    candidates = _build_highlight_candidates(
        answers, lang=lang, p1_leader=p1_leader, goal_share=goal_share, priority_share=priority_share
    )
    used_texts: set[str] = set()
    used_themes: set[str] = set()
    highlights: list[dict] = []

    def can_use(candidate: dict) -> bool:
        if candidate["text"] in used_texts:
            return False
        theme = candidate.get("theme")
        if theme and theme in used_themes:
            return False
        return True

    def mark_used(text: str, theme: str | None) -> None:
        used_texts.add(text)
        if theme:
            used_themes.add(theme)

    def default_candidate(profile_id: str, lang_code: str) -> dict:
        return {
            "id": f"default:{profile_id}",
            "text": C.pick(C.PROFILES[profile_id]["default_highlight"], lang_code),
            "theme": None,
            "target": profile_id,
            "cat_rank": 9,
            "index": 99,
        }

    # 1) main: answer that gave the most points to the primary profile
    primary_candidates = [candidate for candidate in candidates if candidate["target"] == primary]
    primary_candidates.sort(key=lambda candidate: (-candidate["units"], candidate["cat_rank"], candidate["index"]))
    if primary_candidates:
        chosen = primary_candidates[0]
        highlights.append({"slot": "main", "text": chosen["text"], "source": chosen["id"]})
        mark_used(chosen["text"], chosen.get("theme"))
    else:
        default = default_candidate(primary, lang)
        highlights.append({"slot": "main", "text": default["text"], "source": default["id"]})
        mark_used(default["text"], None)

    slots: dict[str, dict] = {}
    # 2) priority: first priority linked to the primary, else first marked priority
    priority_candidates = [candidate for candidate in candidates if candidate["question"] == "priorities"]
    priority_candidates.sort(key=lambda candidate: candidate["index"])
    linked = [candidate for candidate in priority_candidates if candidate["target"] == primary]
    priority_pick = next((candidate for candidate in linked if can_use(candidate)), None)
    if priority_pick is None:
        priority_pick = next((candidate for candidate in priority_candidates if can_use(candidate)), None)
    if priority_pick is not None:
        slots["priority"] = {"slot": "priority", "text": priority_pick["text"], "source": priority_pick["id"]}
        mark_used(priority_pick["text"], priority_pick.get("theme"))

    # 3) secondary: "+ Name" when a secondary profile exists, else reserve
    if secondary:
        slots["secondary"] = {
            "slot": "secondary",
            "text": f"+ {_profile_name(secondary, lang)}",
            "source": f"secondary:{secondary}",
        }

    def reserve_pick() -> dict | None:
        goal_candidates = [candidate for candidate in candidates if candidate["question"] == "goals"]
        goal_candidates.sort(key=lambda candidate: candidate["index"])
        ordered: list[dict] = []
        ordered.extend([candidate for candidate in goal_candidates if candidate["target"] == primary])
        ordered.extend([candidate for candidate in goal_candidates if candidate["target"] != primary])
        ordered.extend(priority_candidates)
        ordered.extend([candidate for candidate in candidates if candidate["question"] == "behavior"])
        ordered.extend([candidate for candidate in candidates if candidate["question"] == "context"])
        for candidate in ordered:
            if can_use(candidate):
                return candidate
        default = default_candidate(primary, lang)
        if default["text"] not in used_texts:
            return default
        return None

    for slot in ("priority", "secondary"):
        if slot in slots:
            continue
        picked = reserve_pick()
        if picked is not None:
            slots[slot] = {"slot": slot, "text": picked["text"], "source": picked["id"]}
            mark_used(picked["text"], picked.get("theme"))

    for slot in ("main", "priority", "secondary"):
        if slot in slots:
            highlights.append(slots[slot])
    return highlights


def _mission(primary: str, goals: list[str], lang: str) -> dict:
    mission = C.PROFILES[primary]["mission"]
    if primary == "selective" and "find_fast" not in goals:
        has_pressure = "blood_pressure" in goals
        has_diabetes = "diabetes" in goals
        variant = None
        if has_pressure and has_diabetes:
            variant = C.SELECTIVE_MISSION_VARIANTS["blood_pressure_and_diabetes"]
        elif has_pressure:
            variant = C.SELECTIVE_MISSION_VARIANTS["blood_pressure_only"]
        elif has_diabetes:
            variant = C.SELECTIVE_MISSION_VARIANTS["diabetes_only"]
        if variant is not None:
            mission = variant
    return {
        "text": C.pick(mission["text"], lang),
        "metric": mission["metric"],
        "metric_label": C.pick(mission["metric_label"], lang),
    }


def _alert_summary(labels: list[str], lang: str) -> str:
    if len(labels) == 1:
        return labels[0]
    if len(labels) == 2:
        return f"{labels[0]} and {labels[1]}" if lang == "en" else f"{labels[0]} e {labels[1]}"
    if len(labels) == 3:
        return _join_and(labels, lang)
    more = len(labels) - 2
    if lang == "en":
        return f"{labels[0]}, {labels[1]} and {more} more"
    return f"{labels[0]}, {labels[1]} e mais {more}"


def _plan_cards(primary: str, answers: dict, restriction_items: list[dict], lang: str) -> list[dict]:
    cards: list[dict] = []

    # highlight card
    priorities = C.normalized_priorities(answers.get("priorities") or [])
    if priorities:
        linked = [priority for priority in priorities if C.PRIORITIES[priority]["profile"] == primary]
        rest = [priority for priority in priorities if priority not in linked]
        chosen_priorities = (linked + rest)[:3]
    else:
        chosen_priorities = list(C.PROFILES[primary]["default_priorities"])[:3]
    if chosen_priorities:
        first_short = C.pick(C.PRIORITIES[chosen_priorities[0]]["short"], lang)
        if lang == "en":
            title = f"{first_short[:1].upper()}{first_short[1:]} in focus"
            listed = _join_and([C.pick(C.PRIORITIES[item]["plural"], lang) for item in chosen_priorities], lang)
            text = f"In every scan, we show {listed} first."
        else:
            title = f"{first_short[:1].upper()}{first_short[1:]} em destaque"
            listed = _join_and([C.pick(C.PRIORITIES[item]["plural"], lang) for item in chosen_priorities], lang)
            text = f"Em cada scan, mostramos primeiro {listed}."
        cards.append({"type": "highlight", "title": title, "text": text})

    # alert card
    if restriction_items:
        labels = [C.restriction_label(item["code"], lang) for item in restriction_items]
        summary = _alert_summary(labels, lang)
        if lang == "en":
            title = f"Automatic alert: {summary}"
            text = f"We always warn when a product contains {_join_or(labels, lang)}."
        else:
            title = f"Alerta automático: {summary}"
            text = f"Avisamos sempre que um produto contiver {_join_or(labels, lang)}."
        cards.append({"type": "alert", "title": title, "text": text})

    # resource card (shown when the person has no restrictions)
    if not restriction_items:
        resource = C.PROFILES[primary]["resource"]
        cards.append(
            {
                "type": "resource",
                "title": C.pick(resource["title"], lang),
                "text": C.pick(resource["text"], lang),
            }
        )

    # swaps card
    goals = C.normalized_goals(answers.get("goals") or [])
    if goals:
        linked = [goal for goal in goals if C.GOALS[goal]["profile"] == primary]
        target_goal = linked[0] if linked else goals[0]
        phrase = C.pick(C.GOALS[target_goal]["goal_phrase"], lang)
        if lang == "en":
            cards.append(
                {
                    "type": "swaps",
                    "title": "Swaps for your goal",
                    "text": f"Better alternatives for {phrase}.",
                }
            )
        else:
            cards.append(
                {
                    "type": "swaps",
                    "title": "Trocas para o seu objetivo",
                    "text": f"Alternativas melhores para {phrase}.",
                }
            )
    return cards


def _confidence(answered: int, lang: str, version: str) -> dict:
    label_version = _version_label(version, lang)
    if lang == "en":
        label = f"Analysis based on {answered} of 5 answers · {label_version}"
    else:
        label = f"Análise baseada em {answered} de 5 respostas · {label_version}"
    return {"answered": answered, "total": 5, "label": label}


def calculate(
    answers: dict,
    chosen_profile: str | None = None,
    *,
    language: str = "pt-BR",
    version: str = C.PROFILES_VERSION,
) -> dict:
    """Calculate the Perfis v1 result from canonical answers."""
    lang = C.normalize_language(language)
    goals = C.normalized_goals(answers.get("goals") or [])
    behavior = answers.get("behavior")
    priorities = C.normalized_priorities(answers.get("priorities") or [])
    restrictions = answers.get("restrictions")
    context = answers.get("context")

    units = {profile_id: 0 for profile_id in C.PROFILE_IDS}
    p1_units = {profile_id: 0 for profile_id in C.PROFILE_IDS}
    contributions: list[dict] = []

    def add(question: str, answer: str, profile_id: str, amount: int) -> None:
        if amount <= 0:
            return
        units[profile_id] += amount
        contributions.append(
            {"question": question, "answer": answer, "profile": profile_id, "units": amount}
        )

    goal_share = C.GOAL_POINTS // len(goals) if goals else 0
    for goal in goals:
        target = C.GOALS[goal]["profile"]
        units[target] += goal_share
        p1_units[target] += goal_share
        contributions.append({"question": "goals", "answer": goal, "profile": target, "units": goal_share})

    p1_leader = _p1_leader(p1_units)
    if behavior:
        target = _resolve_behavior_target(behavior, p1_leader)
        add("behavior", behavior, target, C.BEHAVIOR_POINTS)

    priority_share = C.PRIORITY_POINTS // len(priorities) if priorities else 0
    for priority in priorities:
        add("priorities", priority, C.PRIORITIES[priority]["profile"], priority_share)

    restriction_items = _restriction_items(answers)
    counted_restrictions = min(len(restriction_items), C.RESTRICTION_POINT_CAP)
    if counted_restrictions > 0:
        add("restrictions", str(counted_restrictions), "selective", counted_restrictions * C.RESTRICTION_POINTS_PER_ITEM)

    if context:
        add("context", context, "protector", C.CONTEXTS[context]["units"])

    total_units = sum(units.values())
    minimal = total_units < C.MIN_TOTAL_UNITS
    ranking = _ranking(units, p1_units)
    composition = _composition(ranking, units, total_units)
    reasons = [
        {
            "question": item["question"],
            "answer": item["answer"],
            "profile": item["profile"],
            "points": _fmt_points(item["units"]),
        }
        for item in contributions
    ]

    answered_fields = [
        bool(goals),
        bool(behavior),
        bool(priorities),
        restrictions is not None,
        bool(context),
    ]
    answered = sum(1 for value in answered_fields if value)
    confidence = _confidence(answered, lang, version)

    if minimal:
        primary = "conscious"
        primary_source = "calculated"
        calculated_primary = "conscious"
        secondary = None
        highlights = [
            {
                "slot": "main",
                "text": C.pick(C.PROFILES["conscious"]["default_highlight"], lang),
                "source": "default:conscious",
            }
        ]
        mission = _mission("conscious", goals, lang)
        result = {
            "version": version,
            "status": "incomplete",
            "primary": primary,
            "primary_source": primary_source,
            "calculated_primary": calculated_primary,
            "secondary": None,
            "composition": composition,
            "show_composition": False,
            "reasons": reasons,
            "highlights": highlights,
            "message": C.pick(C.INCOMPLETE_MESSAGE, lang),
            "mission": mission,
            "plan": [],
            "confidence": confidence,
            "share": {
                "name": _profile_name("conscious", lang),
                "secondary": None,
                "highlights": [item["text"] for item in highlights],
                "mascot": "conscious",
            },
        }
        return result

    calculated_primary = ranking[0]
    if chosen_profile and chosen_profile in C.PROFILE_IDS and chosen_profile != calculated_primary:
        primary = chosen_profile
        primary_source = "chosen"
    else:
        primary = calculated_primary
        primary_source = "calculated"

    secondary_candidates = [profile_id for profile_id in ranking if profile_id != primary]
    secondary = next(
        (profile_id for profile_id in secondary_candidates if units[profile_id] * 4 >= total_units),
        None,
    )

    highlights = _compute_highlights(
        answers,
        primary=primary,
        secondary=secondary,
        lang=lang,
        p1_leader=p1_leader,
        goal_share=goal_share,
        priority_share=priority_share,
    )

    message = C.pick(C.PROFILES[primary]["message"], lang)
    if secondary:
        message = f"{message} {C.pick(C.PROFILES[secondary]['secondary_message'], lang)}"

    return {
        "version": version,
        "status": "complete",
        "primary": primary,
        "primary_source": primary_source,
        "calculated_primary": calculated_primary,
        "secondary": secondary,
        "composition": composition,
        "show_composition": True,
        "reasons": reasons,
        "highlights": highlights,
        "message": message,
        "mission": _mission(primary, goals, lang),
        "plan": _plan_cards(primary, answers, restriction_items, lang),
        "confidence": confidence,
        "share": {
            "name": _profile_name(primary, lang),
            "secondary": _profile_name(secondary, lang) if secondary else None,
            "highlights": [item["text"] for item in highlights],
            "mascot": primary,
        },
    }
