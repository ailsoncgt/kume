"""Idempotent seed for Kume's initial category taxonomy."""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from content.categories_seed import CATEGORY_SEED
from content.models import Category


class Command(BaseCommand):
    help = "Cria/atualiza as categorias iniciais do Kume (idempotente por slug)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Mostra o que seria feito sem gravar.")

    @transaction.atomic
    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        created = 0
        updated = 0
        unchanged = 0

        for item in CATEGORY_SEED:
            slug = str(item["slug"])
            parent_slug = item.get("parent")
            parent = None
            if parent_slug:
                parent = Category.objects.filter(slug=parent_slug).first()
                if parent is None:
                    raise CommandError(f"Categoria pai não encontrada para {slug}: {parent_slug}")
            defaults = {
                "name": item["name"],
                "translations": item.get("translations") or {},
                "parent": parent,
                "icon": item.get("icon", ""),
                "order": item.get("order", 0),
                "off_tags": list(item.get("off_tags") or []),
                "is_active": item.get("is_active", True),
            }
            current = Category.objects.filter(slug=slug).first()
            if current is None:
                created += 1
                if not dry_run:
                    Category.objects.create(slug=slug, **defaults)
                continue
            changed = any(getattr(current, field) != value for field, value in defaults.items())
            if changed:
                updated += 1
                if not dry_run:
                    for field, value in defaults.items():
                        setattr(current, field, value)
                    current.save()
            else:
                unchanged += 1

        summary = {
            "created": created,
            "updated": updated,
            "unchanged": unchanged,
            "total": len(CATEGORY_SEED),
            "dry_run": dry_run,
        }
        self.stdout.write(self.style.SUCCESS(json.dumps(summary, ensure_ascii=False)))
