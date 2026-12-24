from django.contrib import admin

from gamification.models import (
    Badge,
    LeagueGroup,
    LeagueMembership,
    LeagueWeek,
    LevelRule,
    PointRule,
    UserBadge,
)


@admin.register(LevelRule)
class LevelRuleAdmin(admin.ModelAdmin):
    list_display = ("order", "code", "name", "min_points", "can_review", "can_suggest_correction")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(PointRule)
class PointRuleAdmin(admin.ModelAdmin):
    list_display = ("action", "points", "description", "is_active")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "order", "is_active")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(UserBadge)
class UserBadgeAdmin(admin.ModelAdmin):
    list_display = ("user", "badge", "unlocked_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(LeagueWeek)
class LeagueWeekAdmin(admin.ModelAdmin):
    list_display = ("start_at", "end_at", "status")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(LeagueGroup)
class LeagueGroupAdmin(admin.ModelAdmin):
    list_display = ("week", "tier", "name")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(LeagueMembership)
class LeagueMembershipAdmin(admin.ModelAdmin):
    list_display = ("group", "user", "points", "rank", "zone")
    readonly_fields = ("id", "created_at", "updated_at")
