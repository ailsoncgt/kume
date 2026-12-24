from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from gamification.models import (
    DEFAULT_LEVELS,
    DEFAULT_POINT_RULES,
    Badge,
    LeagueGroup,
    LeagueMembership,
    LeagueWeek,
    LevelRule,
    PointRule,
    UserBadge,
)


def get_levels() -> list[dict]:
    rows = list(LevelRule.objects.all())
    if rows:
        return [
            {
                "order": row.order,
                "code": row.code,
                "name": row.name,
                "min_points": row.min_points,
                "can_review": row.can_review,
                "can_suggest_correction": row.can_suggest_correction,
            }
            for row in rows
        ]
    return [dict(item) for item in DEFAULT_LEVELS]


def _current_level(levels: list[dict], points: int) -> tuple[dict, dict | None]:
    current = levels[0]
    next_level = None
    for level in levels:
        if level["min_points"] <= points:
            current = level
        elif next_level is None:
            next_level = level
    return current, next_level


def get_level_payload(user, balance: int | None = None) -> dict:
    from ledger.services import get_balance

    points = get_balance(user) if balance is None else balance
    levels = get_levels()
    current, next_level = _current_level(levels, points)
    if next_level is None:
        progress = 100
    else:
        span = max(1, next_level["min_points"] - current["min_points"])
        progress = max(0, min(100, int(round((points - current["min_points"]) * 100 / span))))
    return {
        "code": current["code"],
        "name": current["name"],
        "order": current["order"],
        "points": points,
        "next_level_at": next_level["min_points"] if next_level else None,
        "progress_percent": progress,
    }


def reviewer_eligible(user) -> bool:
    from ledger.services import get_balance

    if getattr(user, "review_suspended", False):
        return False
    current, _ = _current_level(get_levels(), get_balance(user))
    return bool(current.get("can_review"))


def can_review(user) -> bool:
    return reviewer_eligible(user)


def can_suggest_correction(user) -> bool:
    from ledger.services import get_balance

    current, _ = _current_level(get_levels(), get_balance(user))
    return bool(current.get("can_suggest_correction"))


def get_me_payload(user) -> dict:
    from contributions.models import Submission
    from ledger.services import get_balance

    balance = get_balance(user)
    approved = Submission.objects.filter(user=user, status="approved").count()
    pending = Submission.objects.filter(user=user, status__in=["processing", "in_review", "escalated"]).count()
    rejected = Submission.objects.filter(user=user, status="rejected").count()
    decided = approved + rejected
    approval_rate = round(approved * 100 / decided, 1) if decided else 0.0
    return {
        "level": get_level_payload(user, balance),
        "points": balance,
        "approved": approved,
        "pending": pending,
        "approval_rate": approval_rate,
        "reviewer": reviewer_eligible(user),
        "review_suspended": bool(user.review_suspended),
    }


def _badge_current_value(user, criteria: dict) -> int:
    from contributions.models import Submission
    from ledger.services import get_balance
    from library.models import ScanHistoryItem

    kind = str((criteria or {}).get("type") or "")
    if kind == "approved_submissions":
        return Submission.objects.filter(user=user, status="approved").count()
    if kind == "scans":
        return ScanHistoryItem.objects.filter(user=user).count()
    if kind == "points":
        return get_balance(user)
    if kind == "reviews":
        from contributions.models import ReviewAction

        return ReviewAction.objects.filter(reviewer=user).count()
    return 0


def get_badges_payload(user) -> list[dict]:
    badges = list(Badge.objects.filter(is_active=True))
    result = []
    for badge in badges:
        criteria = badge.criteria if isinstance(badge.criteria, dict) else {}
        threshold = int(criteria.get("threshold") or 0) or 1
        current = _badge_current_value(user, criteria)
        unlocked = current >= threshold
        user_badge = None
        if unlocked:
            user_badge, _ = UserBadge.objects.get_or_create(user=user, badge=badge)
        result.append(
            {
                "id": str(badge.id),
                "code": badge.code,
                "name": badge.name,
                "description": badge.description,
                "icon": badge.icon,
                "criteria": criteria,
                "progress_percent": min(100, int(round(current * 100 / threshold))),
                "unlocked": unlocked,
                "unlocked_at": user_badge.unlocked_at if user_badge else None,
            }
        )
    return result


def _week_bounds(now=None):
    now = now or timezone.now()
    start = now - timedelta(days=now.weekday())
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=7)


def get_or_create_current_week(now=None) -> LeagueWeek:
    start, end = _week_bounds(now)
    week, _ = LeagueWeek.objects.get_or_create(start_at=start, defaults={"end_at": end, "status": LeagueWeek.STATUS_OPEN})
    return week


def _get_or_create_membership(user, week: LeagueWeek) -> LeagueMembership:
    existing = LeagueMembership.objects.filter(group__week=week, user=user).select_related("group").first()
    if existing:
        return existing
    with transaction.atomic():
        groups = list(
            LeagueGroup.objects.filter(week=week, tier="bronze")
            .annotate(member_count=Count("memberships"))
            .order_by("created_at")
        )
        group = next((g for g in groups if g.member_count < settings.LEAGUE_GROUP_SIZE), None)
        if group is None:
            group = LeagueGroup.objects.create(week=week, tier="bronze", name=f"Grupo {len(groups) + 1}")
        membership, _ = LeagueMembership.objects.get_or_create(group=group, user=user)
        return membership


def get_league_payload(user) -> dict:
    from ledger.services import approved_points_between

    week = get_or_create_current_week()
    membership = _get_or_create_membership(user, week)
    group = membership.group
    memberships = list(
        LeagueMembership.objects.filter(group=group)
        .select_related("user")
        .order_by("created_at", "id")
    )
    scored = []
    for item in memberships:
        points = approved_points_between(item.user, week.start_at, week.end_at)
        scored.append((item, points))
    scored.sort(key=lambda pair: (-pair[1], pair[0].created_at, str(pair[0].user_id)))
    total = len(scored)
    if total >= 10:
        promotion_count = min(settings.LEAGUE_PROMOTION_COUNT, total)
        demotion_count = min(settings.LEAGUE_DEMOTION_COUNT, total)
    elif total >= 3:
        promotion_count = 1
        demotion_count = 1
    else:
        promotion_count = 0
        demotion_count = 0

    ranking = []
    me_payload = None
    for index, (item, points) in enumerate(scored, start=1):
        if index <= promotion_count:
            zone = "promotion"
        elif index > total - demotion_count:
            zone = "demotion"
        else:
            zone = "safe"
        item.points = points
        item.rank = index
        item.zone = zone
        item.save(update_fields=["points", "rank", "zone", "updated_at"])
        hide_name = False
        try:
            hide_name = bool(item.user.settings.hide_name_in_league)
        except Exception:
            hide_name = False
        display_name = item.user.handle if hide_name else (item.user.name or item.user.handle or "Usuário")
        entry = {
            "rank": index,
            "points": points,
            "zone": zone,
            "user": {
                "id": str(item.user_id),
                "name": display_name,
                "handle": item.user.handle,
                "hidden_name": hide_name,
            },
        }
        ranking.append(entry)
        if item.user_id == user.id:
            me_payload = {"rank": index, "points": points, "zone": zone}
    return {
        "week": {"start_at": week.start_at, "end_at": week.end_at},
        "tier": group.tier,
        "group": str(group.id),
        "me": me_payload,
        "zones": {"promotion": promotion_count, "demotion": demotion_count},
        "ranking": ranking,
    }


def get_rules_payload() -> dict:
    rows = list(PointRule.objects.filter(is_active=True))
    point_rules = (
        [{"action": row.action, "points": row.points, "description": row.description} for row in rows]
        if rows
        else [dict(item) for item in DEFAULT_POINT_RULES]
    )
    return {
        "point_rules": point_rules,
        "levels": get_levels(),
        "badges": [
            {"code": badge.code, "name": badge.name, "description": badge.description, "criteria": badge.criteria}
            for badge in Badge.objects.filter(is_active=True)
        ],
    }
