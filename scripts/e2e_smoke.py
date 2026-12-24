#!/usr/bin/env python
"""End-to-end smoke test for the Kume backend running locally with real Firebase Auth.

Run inside the app container (after the local server is up):

    docker compose exec -T app python scripts/e2e_smoke.py

It creates three temporary Firebase users (submitter, reviewer, staff), exchanges
real Firebase ID tokens via Identity Toolkit (service-account OAuth), exercises
the HTTP API on http://127.0.0.1:8000, and deletes the Firebase users at the end.

This is a destructive smoke test for a local DEV database: run it on a clean DB
(or flush afterwards). It creates products, plans, offline packs and test users.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "kume.settings.dev")
import django  # noqa: E402

django.setup()

import httpx  # noqa: E402
from django.utils import timezone  # noqa: E402
from firebase_admin import auth  # noqa: E402
from firebase_admin import exceptions as fb_exceptions  # noqa: E402
from google.auth.transport.requests import Request  # noqa: E402
from google.oauth2 import service_account  # noqa: E402

from accounts.models import User  # noqa: E402
from catalog.models import Additive, Product, ProductSlugAlias  # noqa: E402
from catalog.services import ingest_mapped_product  # noqa: E402
from content.models import AppConfig, Category  # noqa: E402
from core.models import AuditLog  # noqa: E402
from gamification.models import Badge  # noqa: E402
from integrations.firebase.auth import _load_credentials  # noqa: E402
from ledger.services import award_points  # noqa: E402
from offline.models import OfflinePack  # noqa: E402
from offline.services import build_pack_release  # noqa: E402
from subscriptions.models import Plan, StoreProduct, Subscription  # noqa: E402

BASE_URL = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000")
PASSWORD = "KumeE2E#2026"
RUN = uuid.uuid4().hex[:8]
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)

PASSED = 0
FAILED: list[str] = []
FIREBASE_UIDS: list[str] = []
HTTP = httpx.Client(base_url=BASE_URL, timeout=30.0, follow_redirects=False)


def check(name: str, condition: bool, detail: str = "") -> bool:
    global PASSED
    if condition:
        PASSED += 1
        print(f"  ok   {name}")
        return True
    FAILED.append(f"{name} :: {detail}")
    print(f"  FAIL {name} :: {detail}")
    return False


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def api(method: str, path: str, *, token: str | None = None, expected=200, json_body=None, content=None, headers=None):
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    kwargs = {}
    if json_body is not None:
        kwargs["json"] = json_body
    if content is not None:
        kwargs["content"] = content
    response = HTTP.request(method, path, headers=hdrs, **kwargs)
    allowed = expected if isinstance(expected, (tuple, list, set)) else (expected,)
    check(f"{method} {path} -> {allowed}", response.status_code in allowed, f"got {response.status_code}: {response.text[:350]}")
    return response


# ---------------------------------------------------------------------------
# Real Firebase helpers
# ---------------------------------------------------------------------------


def _sa_credentials():
    info = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT_JSON"])
    creds = service_account.Credentials.from_service_account_info(
        info,
        scopes=[
            "https://www.googleapis.com/auth/cloud-platform",
            "https://www.googleapis.com/auth/identitytoolkit",
        ],
    )
    creds.refresh(Request())
    return creds


def sign_in_id_token(email: str, password: str) -> str:
    creds = _sa_credentials()
    body = {"email": email, "password": password, "returnSecureToken": True}
    request = urllib.request.Request(
        "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + creds.token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode())
    return payload["idToken"]


def create_firebase_user(prefix: str, display_name: str) -> dict:
    email = f"e2e.{prefix}.{RUN}@kume.test"
    fb_user = auth.create_user(email=email, password=PASSWORD, display_name=display_name)
    FIREBASE_UIDS.append(fb_user.uid)
    token = sign_in_id_token(email, PASSWORD)
    return {"uid": fb_user.uid, "email": email, "name": display_name, "token": token}


def cleanup_firebase_users() -> None:
    for uid in FIREBASE_UIDS:
        try:
            auth.delete_user(uid)
        except fb_exceptions.FirebaseError:
            pass


# ---------------------------------------------------------------------------
# Seed data (ORM) for content, catalog, plans, offline pack and badges
# ---------------------------------------------------------------------------


def seed_content_and_catalog():
    AppConfig.objects.update_or_create(
        key="default",
        defaults={
            "min_app_version_ios": "1.0.0",
            "min_app_version_android": "1.0.1",
            "flags": {"premium_enabled": True},
            "texts": {"welcome": "Olá, Kume"},
        },
    )
    root = Category.objects.create(slug="biscoitos", name="Biscoitos", icon="cookie", off_tags=["en:biscuits"])
    child = Category.objects.create(slug="bolachas", name="Bolachas", parent=root, order=1, off_tags=["en:biscuits"])

    product_a = ingest_mapped_product(
        {
            "barcode": "7891234567890",
            "name": "Club Social Integral",
            "brand": "Club Social",
            "quantity": "144 g",
            "categories_tags": ["biscuits"],
            "ingredients_text": "Farinha de trigo, açúcar, sal",
            "ingredients": [
                {"position": 1, "text": "Farinha de trigo", "is_additive": False},
                {"position": 2, "text": "Açúcar", "is_additive": False},
                {"position": 3, "text": "Sal", "is_additive": False},
            ],
            "additives": ["INS 621"],
            "allergens": ["gluten"],
            "traces": [],
            "nutrition": {"proteins_100g": 5, "sugars_100g": 12, "salt_100g": 1.2, "energy_kcal_100g": 450},
            "attributes": {"nutriscore_grade": "c", "nova_group": 3},
            "image_urls": ["https://images.openfoodfacts.org/front-club-social.jpg"],
        },
        source_name="Open Food Facts",
        source_url="https://world.openfoodfacts.org/product/7891234567890",
        raw_source={"seed": True},
    )
    product_better = ingest_mapped_product(
        {
            "barcode": "7891234567891",
            "name": "Integral Melhor",
            "brand": "Marca Boa",
            "quantity": "200 g",
            "categories_tags": ["biscuits"],
            "ingredients_text": "Aveia integral, arroz integral",
            "ingredients": [
                {"position": 1, "text": "Aveia integral", "is_additive": False},
                {"position": 2, "text": "Arroz integral", "is_additive": False},
            ],
            "additives": [],
            "allergens": [],
            "traces": [],
            "nutrition": {"proteins_100g": 20, "sugars_100g": 1, "salt_100g": 0.2, "energy_kcal_100g": 300},
            "attributes": {"nutriscore_grade": "a", "nova_group": 1},
            "image_urls": ["https://images.openfoodfacts.org/front-integral.jpg"],
        },
        source_name="Open Food Facts",
        raw_source={"seed": True},
    )
    Additive.objects.filter(code="INS 621").update(
        name="Glutamato monossódico",
        function="Realçador de sabor",
        description="Aditivo realçador de sabor.",
        risk_level="moderate",
        aliases=["E621"],
        sources=["Open Food Facts"],
    )

    plan = Plan.objects.create(
        code=f"kume_premium_{RUN}",
        name="Kume Premium",
        description="Todos os recursos premium",
        price="19.90",
        currency="BRL",
        period="monthly",
        entitlements=["family", "insights", "offline", "advanced_filters"],
        family_seats=5,
        order=1,
    )
    StoreProduct.objects.create(plan=plan, provider="app_store", product_id="app.kume.premium")
    StoreProduct.objects.create(plan=plan, provider="google_play", product_id="kume.premium", base_plan_id="monthly")
    Badge.objects.create(code="scanner_e2e", name="Escaneador", description="Fez pelo menos 1 scan", criteria={"type": "scans", "threshold": 1}, order=1)
    Badge.objects.create(code="first_approved", name="Primeira aprovação", description="Teve 1 contribuição aprovada", criteria={"type": "approved_submissions", "threshold": 1}, order=2)
    return product_a, product_better, plan, root, child


# ---------------------------------------------------------------------------
# Helpers for the submission flow
# ---------------------------------------------------------------------------


def upload_and_submit(token: str, barcode: str) -> dict:
    r = api(
        "POST",
        "/submissions/upload-url/",
        token=token,
        expected=201,
        json_body={"barcode": barcode, "photos": [{"kind": "front", "content_type": "image/png"}]},
    )
    try:
        ticket = r.json()["tickets"][0]
    except Exception:
        return {"id": None, "ticket": None}
    upload = HTTP.put(ticket["upload_url"], content=PNG_1X1, headers={"Content-Type": "image/png"})
    check(f"PUT upload local {barcode}", upload.status_code == 200 and upload.json().get("uploaded") is True, upload.text[:250])
    created = api(
        "POST",
        "/submissions/",
        token=token,
        expected=201,
        json_body={"barcode": barcode, "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
    )
    submission_id = created.json().get("id") if created.status_code == 201 else None
    if not submission_id:
        return {"id": None, "ticket": ticket}
    deadline = time.time() + 25
    final = None
    while time.time() < deadline:
        listing = HTTP.get("/submissions/?page_size=50", headers={"Authorization": f"Bearer {token}"})
        for item in listing.json().get("results", []):
            if item["id"] == submission_id:
                final = item
                if item["status"] != "processing":
                    break
        if final and final["status"] != "processing":
            break
        time.sleep(0.6)
    check(
        f"submission {barcode} extracted by worker",
        bool(final) and final["status"] == "in_review" and final.get("extraction", {}).get("provider") == "fake",
        str(final)[:300] if final else "no submission found",
    )
    return final or {"id": submission_id, "ticket": ticket}


def main() -> int:
    print("Kume E2E smoke run:", RUN)
    _load_credentials()
    global HTTP
    health = HTTP.get("/health")
    if health.status_code != 200:
        print("Server is not healthy:", health.status_code, health.text)
        return 2

    section("Seed content, catalog, plans, badges")
    product_a, product_better, plan, root_cat, child_cat = seed_content_and_catalog()
    product_a_id = str(product_a.id)
    product_better_id = str(product_better.id)
    check("seed products quality", product_a.score.quality_score == 54 and product_better.score.quality_score == 90, f"{product_a.score.quality_score}/{product_better.score.quality_score}")

    section("Public / content endpoints")
    api("GET", "/health", expected=200)
    cfg = api("GET", "/core/config/", expected=200).json()
    check("config seeded", cfg.get("min_app_version", {}).get("ios") == "1.0.0" and cfg.get("flags", {}).get("premium_enabled") is True, str(cfg)[:200])
    questions = api("GET", "/core/onboarding/questions/", expected=200).json()
    check(
        "onboarding questions perfis-v1",
        questions["version"] == "perfis-v1"
        and [q["id"] for q in questions["questions"]] == ["goals", "behavior", "priorities", "restrictions", "context"]
        and questions["questions"][3]["type"] == "restrictions",
        str(questions)[:250],
    )
    preview = api(
        "POST",
        "/core/onboarding/profile-preview/",
        expected=200,
        json_body={
            "answers": {
                "goals": ["muscle_gain"],
                "behavior": "ingredients",
                "priorities": ["protein", "additives"],
                "restrictions": {"allergies": ["milk"], "intolerances": ["gluten"]},
                "context": "just_me",
            }
        },
    ).json()
    check(
        "profile preview perfis-v1",
        preview["version"] == "perfis-v1"
        and preview["status"] == "complete"
        and preview["primary"] == "performance"
        and preview["secondary"] == "investigator"
        and len(preview["highlights"]) == 3
        and preview["plan"][0]["type"] == "highlight"
        and preview["confidence"]["answered"] == 5,
        str(preview)[:250],
    )
    api("POST", "/core/onboarding/profile-preview/", expected=400, json_body={"answers": {"goals": ["nope"]}})
    tree = api("GET", "/core/categories/", expected=200).json()["categories"]
    check("categories tree", len(tree) == 1 and tree[0]["slug"] == "biscoitos" and tree[0]["children"][0]["slug"] == "bolachas", str(tree)[:250])
    methodology = api("GET", "/core/methodology/", expected=200).json()
    check(
        "methodology v1 + perfis-v1",
        methodology["version"] == "v1"
        and "nutriscore" in methodology["weights"]
        and methodology["profiles"]["version"] == "perfis-v1"
        and len(methodology["profiles"]["profiles"]) == 6,
        str(methodology)[:200],
    )
    plans = api("GET", "/premium/plans/", expected=200).json()["plans"]
    check("public plans", len(plans) == 1 and plans[0]["price"] == 19.9 and len(plans[0]["store_products"]) == 2, str(plans)[:250])
    rules = api("GET", "/gamification/rules/", expected=200).json()
    check("public gamification rules", len(rules["point_rules"]) == 2 and len(rules["levels"]) == 4 and len(rules["badges"]) == 2, str(rules)[:200])

    section("Create temp Firebase users and exchange real ID tokens")
    u1 = create_firebase_user("submitter", "E2E Submitter")
    u2 = create_firebase_user("reviewer", "E2E Reviewer")
    u3 = create_firebase_user("staff", "E2E Staff")
    check("real Firebase ID tokens obtained", all(len(u["token"]) > 200 for u in (u1, u2, u3)), "token exchange failed")

    section("Products / Share (public)")
    scan_public = api("GET", "/products/barcode/7891234567890/", expected=200).json()
    check("public scan payload", scan_public["id"] == product_a_id and scan_public["quality"] == {"score": 54, "label": "regular"} and "for_you" not in scan_public and "safety" not in scan_public, str(scan_public)[:250])
    check("public scan share_url", scan_public["share_url"] == f"https://kume.app/p/{product_a.slug}-{product_a.id}", scan_public.get("share_url", ""))
    api("GET", "/products/barcode/7890000009999/", expected=404)
    missing_product = api("GET", "/products/barcode/7890000009999/", expected=404).json()
    check("missing product code + queue_status", missing_product.get("code") == "PRODUCT_NOT_FOUND" and missing_product.get("queue_status") == "none", str(missing_product))
    api("GET", "/products/barcode/123/", expected=400)
    anon = api(
        "POST",
        "/products/barcode/7891234567890/for-you/",
        expected=200,
        json_body={"goal": "weight_loss", "restrictions": [], "allergies": ["gluten"], "avoid_additives": ["INS 621"]},
    ).json()
    check("anonymous for-you", anon["for_you"]["label"] == "avoid" and anon["safety"]["status"] == "alert", str(anon)[:250])
    anon_en = api(
        "POST",
        "/products/barcode/7891234567890/for-you/",
        expected=200,
        json_body={"goal": "weight_loss", "allergies": ["gluten"], "language": "en"},
    ).json()
    check("anonymous for-you english", any("Contains profile allergen: gluten." in r for r in anon_en["for_you"]["reasons"]), str(anon_en)[:300])
    anon_typed = api(
        "POST",
        "/products/barcode/7891234567890/for-you/",
        expected=200,
        json_body={
            "answers": {
                "goals": ["diabetes"],
                "priorities": ["added_sugar"],
                "restrictions": {"allergies": ["milk"], "intolerances": ["gluten"], "preferences": ["vegan"]},
            },
            "language": "en",
        },
    ).json()
    check(
        "anonymous for-you perfis-v1 answers",
        anon_typed["for_you"]["label"] == "avoid"
        and any("Contains gluten (profile intolerance)." in r for r in anon_typed["for_you"]["reasons"])
        and any("High sugar content." in r for r in anon_typed["for_you"]["reasons"])
        and anon_typed["safety"]["status"] == "warning",
        str(anon_typed)[:300],
    )
    share = api("GET", f"/share/products/{product_a_id}/", expected=200).json()
    check("public share payload has no for_you", share["id"] == product_a_id and "for_you" not in share and "safety" not in share, str(share)[:200])
    og = api("GET", f"/share/products/{product_a_id}/og-image/", expected=200)
    check("og image png + etag", og.content.startswith(b"\x89PNG") and og.headers.get("content-type") == "image/png" and bool(og.headers.get("etag")), og.headers.get("content-type", ""))
    if og.headers.get("etag"):
        cached = HTTP.get(f"/share/products/{product_a_id}/og-image/", headers={"If-None-Match": og.headers["etag"]})
        check("og image 304 with etag", cached.status_code == 304, str(cached.status_code))
    redirect = api("GET", "/share/barcode/7891234567890/", expected=302)
    check("share barcode redirect", redirect.headers.get("location") == scan_public["share_url"], redirect.headers.get("location", ""))

    section("Auth edge cases with real Firebase")
    api("GET", "/users/login/", expected=401)
    api("GET", "/users/login/", token="not-a-valid-token", expected=401)
    no_account = api("GET", "/users/login/", token=u1["token"], expected=404).json()
    check("valid token without account -> 404 USER_NOT_FOUND", no_account.get("code") == "USER_NOT_FOUND", str(no_account))

    section("Signup / login / profile flow (real Firebase)")
    signup_answers = {
        "goals": ["muscle_gain"],
        "behavior": "ingredients",
        "priorities": ["protein", "additives"],
        "restrictions": {
            "allergies": ["milk", "gluten"],
            "intolerances": ["lactose"],
            "preferences": ["vegan"],
        },
        "context": "just_me",
    }
    signup_body = {
        "name": "E2E Submitter",
        "email": u1["email"],
        "country": "BR",
        "answers": signup_answers,
        "chosen_profile": "investigator",
        "profile": {"avoid_additives": ["INS 621", "e211"]},
        "local_scans": [{"barcode": "7890000000100", "scanned_at": "2026-12-22T10:00:00Z"}],
    }
    signup = api("POST", "/users/", token=u1["token"], expected=201, json_body=signup_body).json()
    u1_id = signup["id"]
    u1_handle = signup["handle"]
    check(
        "signup defines full perfis-v1 profile",
        signup["email"] == u1["email"]
        and signup["country"] == "BR"
        and signup["profile"]["goal"] == "muscle_gain"
        and signup["profile"]["allergies"] == ["milk", "gluten"]
        and signup["profile"]["restrictions"] == ["lactose", "vegan"]
        and signup["profile"]["avoid_additives"] == ["INS 621", "INS 211"]
        and signup["profile"]["quiz_version"] == "perfis-v1"
        and signup["profile"]["chosen_profile"] == "investigator"
        and signup["identity"]["version"] == "perfis-v1"
        and signup["identity"]["status"] == "complete"
        and signup["identity"]["primary"] == "investigator"
        and signup["identity"]["primary_source"] == "chosen"
        and signup["identity"]["calculated_primary"] == "performance"
        and signup["identity"]["secondary"] == "performance"
        and signup["identity"]["confidence"]["answered"] == 5
        and signup["flags"]["profile_complete"] is True
        and signup["plan"]["is_premium"] is False
        and signup["level"]["code"] == "novato"
        and signup["billing_ids"]["app_account_token"],
        str(signup)[:400],
    )
    repeat_signup = api("POST", "/users/", token=u1["token"], expected=200, json_body={"name": "Outro"}).json()
    check("signup idempotent 200 same user", repeat_signup["id"] == u1_id and repeat_signup["name"] == "E2E Submitter", str(repeat_signup)[:200])
    api("PATCH", "/users/", token=u1["token"], expected=200, json_body={"name": "E2E Submitter Atualizado"})
    login = api("GET", "/users/login/", token=u1["token"], expected=200).json()
    check(
        "login returns updated name + identity",
        login["name"] == "E2E Submitter Atualizado"
        and login["id"] == u1_id
        and login["identity"]["primary"] == "investigator"
        and login["identity"]["share"]["name"] == "O Investigador"
        and login["profile"]["goals"] == ["muscle_gain"],
        str(login)[:250],
    )
    profile = api("GET", "/users/profile/", token=u1["token"], expected=200).json()
    check(
        "profile GET returns answers/identity",
        profile["goal"] == "muscle_gain"
        and profile["avoid_additives"] == ["INS 621", "INS 211"]
        and profile["allergies"] == ["milk", "gluten"]
        and profile["restrictions"] == ["lactose", "vegan"]
        and profile["answers"]["goals"] == ["muscle_gain"]
        and profile["chosen_profile"] == "investigator"
        and profile["quiz_version"] == "perfis-v1"
        and profile["version"] == 1
        and profile["identity"]["primary"] == "investigator",
        str(profile)[:400],
    )
    legacy_updated = api(
        "PUT",
        "/users/profile/",
        token=u1["token"],
        expected=200,
        json_body={"goal": "weight_loss", "restrictions": ["lactose"], "allergies": ["milk"], "avoid_additives": ["e621"]},
    ).json()
    check(
        "profile PUT legacy mirrors keep identity",
        legacy_updated["goal"] == "weight_loss"
        and legacy_updated["avoid_additives"] == ["INS 621"]
        and legacy_updated["restrictions"] == ["lactose"]
        and legacy_updated["allergies"] == ["milk"]
        and legacy_updated["identity"]["primary"] == "investigator"
        and legacy_updated["primary_changed"] is False
        and legacy_updated["profile_switched"] is False
        and legacy_updated["version"] == 2,
        str(legacy_updated)[:350],
    )
    updated_profile = api(
        "PUT",
        "/users/profile/",
        token=u1["token"],
        expected=200,
        json_body={
            "answers": {
                "goals": ["less_ultra_processed"],
                "priorities": ["added_sugar"],
                "restrictions": {"allergies": ["gluten"]},
                "context": "family_kids",
            },
            "chosen_profile": None,
            "avoid_additives": ["e621"],
        },
    ).json()
    check(
        "profile PUT perfis-v1 recalculates with flags",
        updated_profile["identity"]["primary"] == "protector"
        and updated_profile["identity"]["calculated_primary"] == "protector"
        and updated_profile["identity"]["primary_source"] == "calculated"
        and updated_profile["identity"]["secondary"] == "conscious"
        and updated_profile["identity"]["highlights"][0]["text"] == "Família com crianças"
        and updated_profile["primary_changed"] is True
        and updated_profile["profile_switched"] is True
        and updated_profile["goal"] == "healthy_eating"
        and updated_profile["allergies"] == ["gluten"]
        and updated_profile["restrictions"] == []
        and updated_profile["avoid_additives"] == ["INS 621"]
        and updated_profile["chosen_profile"] is None
        and updated_profile["version"] == 3,
        str(updated_profile)[:450],
    )
    chosen_only = api(
        "PUT",
        "/users/profile/",
        token=u1["token"],
        expected=200,
        json_body={"chosen_profile": "conscious"},
    ).json()
    check(
        "profile PUT chosen_profile without answers",
        chosen_only["identity"]["primary"] == "conscious"
        and chosen_only["identity"]["primary_source"] == "chosen"
        and chosen_only["identity"]["calculated_primary"] == "protector"
        and chosen_only["profile_switched"] is True
        and chosen_only["primary_changed"] is False
        and chosen_only["chosen_profile"] == "conscious"
        and chosen_only["version"] == 4,
        str(chosen_only)[:300],
    )
    cleared = api(
        "PUT",
        "/users/profile/",
        token=u1["token"],
        expected=200,
        json_body={"chosen_profile": None},
    ).json()
    check(
        "profile PUT clear chosen_profile returns to calculated",
        cleared["identity"]["primary"] == "protector"
        and cleared["identity"]["primary_source"] == "calculated"
        and cleared["profile_switched"] is True
        and cleared["chosen_profile"] is None
        and cleared["version"] == 5,
        str(cleared)[:300],
    )
    invalid_answer = api(
        "PUT",
        "/users/profile/",
        token=u1["token"],
        expected=400,
        json_body={"answers": {"goals": ["nope"]}},
    ).json()
    check("profile PUT invalid answer INVALID_ANSWER", invalid_answer.get("code") == "INVALID_ANSWER" and "goals" in invalid_answer.get("errors", {}), str(invalid_answer))
    api("PUT", "/users/profile/", token=u1["token"], expected=400, json_body={"goal": "x", "allergies": "gluten"})
    settings_resp = api(
        "PATCH",
        "/users/settings/",
        token=u1["token"],
        expected=200,
        json_body={"language": "en", "push_enabled": True, "hide_name_in_league": False, "privacy": {"analytics": False}},
    ).json()
    check("settings PATCH", settings_resp["language"] == "en" and settings_resp["privacy"] == {"analytics": False}, str(settings_resp))
    api("GET", "/users/settings/", token=u1["token"], expected=200)
    en_scan = api("GET", "/products/barcode/7891234567890/", token=u1["token"], expected=200).json()
    check("authenticated scan english + safety", any("Contains profile allergen: gluten." in r for r in en_scan["for_you"]["reasons"]) and en_scan["safety"]["status"] == "alert", str(en_scan.get("for_you"))[:300])
    api("PATCH", "/users/settings/", token=u1["token"], expected=200, json_body={"language": "pt-BR"})
    photo_b64 = base64.b64encode(PNG_1X1).decode()
    photo = api("POST", "/users/profile-photo", token=u1["token"], expected=200, json_body={"photo": f"data:image/png;base64,{photo_b64}"}).json()
    check("profile photo upload", "/media/profile_photos/" in photo.get("profile_photo_url", ""), str(photo))
    photo_get = HTTP.get(photo["profile_photo_url"])
    check("profile photo served", photo_get.status_code == 200 and photo_get.content.startswith(b"\x89PNG"), str(photo_get.status_code))
    login_photo = api("GET", "/users/login/", token=u1["token"], expected=200).json()["profile_photo_url"]
    check("login exposes profile photo", login_photo == photo["profile_photo_url"], str(login_photo))
    history_after_signup = api("GET", "/history/", token=u1["token"], expected=200).json()
    signup_scan_barcodes = {item["barcode"] for item in history_after_signup["results"]}
    check("local_scans persisted at signup", history_after_signup["count"] >= 2 and "7890000000100" in signup_scan_barcodes, str(history_after_signup)[:200])

    # Signup reviewer + staff (real Firebase tokens)
    u2_signup = api("POST", "/users/", token=u2["token"], expected=201, json_body={"name": "E2E Reviewer", "email": u2["email"], "country": "BR"}).json()
    u3_signup = api("POST", "/users/", token=u3["token"], expected=201, json_body={"name": "E2E Staff", "email": u3["email"], "country": "BR"}).json()
    u2_id, u3_id = u2_signup["id"], u3_signup["id"]
    reviewer = User.objects.get(pk=u2_id)
    award_points(reviewer, 600, source="adjustment", idempotency_key=f"e2e-seed-reviewer-{RUN}", description="Seed reviewer points")
    User.objects.filter(pk=u3_id).update(is_staff=True)
    public_profile = api("GET", f"/users/public/{u1_handle}/", expected=200).json()
    check("public profile", public_profile["handle"] == u1_handle and public_profile["level"]["code"] == "novato" and "email" not in public_profile, str(public_profile)[:200])

    section("Authenticated product endpoints")
    full_scan = api("GET", "/products/barcode/7891234567890/", token=u1["token"], expected=200).json()
    check("authenticated scan includes for_you/safety", full_scan["safety"]["status"] == "alert" and full_scan["for_you"]["label"] == "avoid", str(full_scan.get("safety")))
    detail = api("GET", f"/products/{product_a_id}/", token=u1["token"], expected=200).json()
    check("product detail", detail["id"] == product_a_id and detail["for_you"]["percent"] <= 100 and "safety" in detail, str(detail)[:160])
    ingredients = api("GET", f"/products/{product_a_id}/ingredients/", token=u1["token"], expected=200).json()
    check("product ingredients", ingredients["additives"] == ["INS 621"] and ingredients["allergens_present"] == ["gluten"], str(ingredients)[:200])
    for code in ("INS 621", "E621", "621"):
        additive = api("GET", f"/products/additives/{code}/", token=u1["token"], expected=200).json()
        check(f"additive detail {code}", additive["code"] == "INS 621" and additive["name"] == "Glutamato monossódico", str(additive)[:120])
    api("GET", "/products/additives/E999/", token=u1["token"], expected=404)
    alts = api("GET", f"/products/{product_a_id}/alternatives/", token=u1["token"], expected=200).json()["results"]
    check("alternatives free", [a["id"] for a in alts] == [product_better_id], str(alts)[:180])
    api("GET", f"/products/{product_a_id}/alternatives/?filter=more_protein", token=u1["token"], expected=403)
    compare = api("GET", f"/products/compare/?ids={product_a_id},{product_better_id}", token=u1["token"], expected=200).json()["results"]
    check("compare two products", [c["id"] for c in compare] == [product_a_id, product_better_id], str(compare)[:160])
    api("GET", f"/products/compare/?ids={product_a_id}", token=u1["token"], expected=400)
    search = api("GET", "/products/search/?q=Club", token=u1["token"], expected=200).json()
    check("search by name", search["count"] == 1 and search["results"][0]["id"] == product_a_id, str(search)[:200])
    search_cat = api("GET", "/products/search/?category=bolachas", token=u1["token"], expected=200).json()
    check("search by category", search_cat["count"] == 2 and {"count", "page", "page_size", "results"} <= set(search_cat), str(search_cat)[:160])
    api("GET", "/products/00000000-0000-0000-0000-000000000000/", token=u1["token"], expected=404)

    section("Collections: history, favorites, shopping list, share events")
    batch = {
        "items": [
            {"barcode": "7890000000300", "source": "offline", "scanned_at": "2026-12-20T10:00:00Z", "client_scan_id": str(uuid.uuid4())},
            {"barcode": "7891234567890", "source": "offline", "scanned_at": "2026-12-20T11:00:00Z"},
        ]
    }
    batch_resp = api("POST", "/history/", token=u1["token"], expected=200, json_body=batch).json()
    check("history batch accepted", batch_resp["accepted"] == 2 and batch_resp["duplicates"] == 0 and batch_resp["errors"] == [], str(batch_resp))
    replay = api("POST", "/history/", token=u1["token"], expected=200, json_body=batch).json()
    check("history batch idempotent", replay["accepted"] == 0 and replay["duplicates"] == 2, str(replay))
    history = api("GET", "/history/?page=1", token=u1["token"], expected=200).json()
    check("history list", history["count"] >= 2 and any(item["barcode"] == "7890000000300" for item in history["results"]), str(history)[:160])
    item_id = next(item["id"] for item in history["results"] if item["barcode"] == "7890000000300")
    api("DELETE", f"/history/{item_id}/", token=u1["token"], expected=204)
    api("DELETE", f"/history/{item_id}/", token=u1["token"], expected=404)
    api("DELETE", "/history/", token=u1["token"], expected=204)
    check("history cleared", api("GET", "/history/", token=u1["token"], expected=200).json()["count"] == 0)

    fav = api("POST", "/favorites/", token=u1["token"], expected=201, json_body={"product_id": product_a_id}).json()
    fav_again = api("POST", "/favorites/", token=u1["token"], expected=200, json_body={"product_id": product_a_id}).json()
    check("favorite idempotent", fav["id"] == fav_again["id"] and fav["product"]["id"] == product_a_id, str(fav)[:160])
    favs = api("GET", "/favorites/", token=u1["token"], expected=200).json()
    check("favorites list", favs["count"] == 1 and favs["results"][0]["product"]["for_you"]["label"] == "avoid", str(favs)[:200])
    api("DELETE", f"/favorites/{product_a_id}/", token=u1["token"], expected=204)
    api("DELETE", f"/favorites/{product_a_id}/", token=u1["token"], expected=204)
    check("favorite removed", api("GET", "/favorites/", token=u1["token"], expected=200).json()["count"] == 0)

    shop = api("POST", "/shopping-list/", token=u1["token"], expected=201, json_body={"product_id": product_a_id, "quantity": "2"}).json()
    api("POST", "/shopping-list/", token=u1["token"], expected=201, json_body={"custom_name": "Pão integral"})
    api("POST", "/shopping-list/", token=u1["token"], expected=400, json_body={})
    listed_shop = api("GET", "/shopping-list/", token=u1["token"], expected=200).json()
    check("shopping list", listed_shop["count"] == 2 and any(i["custom_name"] == "Pão integral" for i in listed_shop["results"]), str(listed_shop)[:200])
    api("DELETE", f"/shopping-list/{shop['id']}/", token=u1["token"], expected=204)
    api("DELETE", f"/shopping-list/{shop['id']}/", token=u1["token"], expected=404)
    check("shopping list delete", api("GET", "/shopping-list/", token=u1["token"], expected=200).json()["count"] == 1)

    share_event = api("POST", "/share/events/", token=u1["token"], expected=201, json_body={"product_id": product_a_id, "channel": "whatsapp"}).json()
    check("share event", "id" in share_event, str(share_event))
    api("POST", "/share/events/", token=u1["token"], expected=400, json_body={"product_id": product_a_id, "channel": "fax"})

    section("Messenger")
    api("POST", "/messenger/device", token=u1["token"], expected=201, json_body={"registration_id": "e2e-token-1", "type": "android", "device_id": "e2e-device-1"})
    api("POST", "/messenger/device", token=u1["token"], expected=400, json_body={"registration_id": "x"})
    notifications_empty = api("GET", "/messenger/notifications/?page=1", token=u1["token"], expected=200).json()
    check("notifications inbox paginated envelope", "results" in notifications_empty and "count" in notifications_empty, str(notifications_empty)[:160])
    api("POST", "/messenger/notifications/read/", token=u1["token"], expected=200, json_body={})
    disabled = api("POST", "/messenger/device/disable", token=u1["token"], expected=200, json_body={"device_id": "e2e-device-1"}).json()
    check("device disable", disabled.get("message") == "device_disabled", str(disabled))
    unknown_device = api("POST", "/messenger/device/disable", token=u1["token"], expected=404, json_body={"device_id": "nao-existe"})
    check("unknown device code", unknown_device.json().get("code") == "DEVICE_NOT_FOUND", unknown_device.text[:120])

    section("Premium gating before subscription")
    for path in ("/premium/family/", "/premium/insights/?period=week", "/premium/offline/manifest/"):
        denied = api("GET", path, token=u1["token"], expected=403)
        check(f"premium gate {path}", denied.json().get("code") == "PREMIUM_REQUIRED", denied.text[:120])
    api("POST", "/premium/family/", token=u1["token"], expected=403, json_body={"name": "X"})
    api("GET", f"/products/{product_a_id}/family/", token=u1["token"], expected=403)
    entitlements_free = api("GET", "/premium/entitlements/", token=u1["token"], expected=200).json()
    check("free entitlements false", entitlements_free["is_premium"] is False and not any(entitlements_free["entitlements"].values()), str(entitlements_free))
    api("POST", "/premium/verify/", token=u1["token"], expected=400, json_body={})
    unavailable = api("POST", "/premium/verify/", token=u1["token"], expected=503, json_body={"provider": "app_store", "signed_transaction": "x"})
    check("store verify unavailable without Apple config", unavailable.json().get("code") == "SERVICE_UNAVAILABLE", unavailable.text[:150])
    api("POST", "/premium/restore/", token=u1["token"], expected=400, json_body={})
    api("POST", "/premium/webhooks/app-store/", expected=400, json_body={})
    api("POST", "/premium/webhooks/app-store/", expected=503, json_body={"signedPayload": "x"})
    google_no_auth = api("POST", "/premium/webhooks/google-play/", expected=401, json_body={"message": {"messageId": "m1"}})
    check("google webhook requires OIDC", google_no_auth.json().get("code") == "UNAUTHENTICATED", google_no_auth.text[:120])
    google_unconfigured = api("POST", "/premium/webhooks/google-play/", expected=503, headers={"Authorization": "Bearer fake"}, json_body={"message": {"messageId": "m1", "data": "e30="}})
    check("google webhook unavailable without config", google_unconfigured.json().get("code") == "SERVICE_UNAVAILABLE", google_unconfigured.text[:150])

    # Seed an active subscription directly (store verification is not configured in dev).
    Subscription.objects.create(
        user_id=u1_id,
        provider="app_store",
        product_id="app.kume.premium",
        plan=plan,
        status=Subscription.STATUS_ACTIVE,
        expires_at=timezone.now() + timedelta(days=30),
        original_transaction_id=f"e2e-sub-{RUN}",
    )
    entitlements_paid = api("GET", "/premium/entitlements/", token=u1["token"], expected=200).json()
    check("premium entitlements active", entitlements_paid["is_premium"] is True and all(entitlements_paid["entitlements"].values()), str(entitlements_paid))
    login_premium = api("GET", "/users/login/", token=u1["token"], expected=200).json()
    check("login reflects premium plan", login_premium["plan"]["is_premium"] is True and login_premium["plan"]["plan"]["name"] == "Kume Premium", str(login_premium.get("plan")))

    section("Premium features: family, alternatives filter, insights, offline")
    family_empty = api("GET", "/premium/family/", token=u1["token"], expected=200).json()
    check("family seats", family_empty["members"] == [] and family_empty["seats"] == 5, str(family_empty))
    member = api("POST", "/premium/family/", token=u1["token"], expected=201, json_body={"name": "João", "goal": "muscle_gain", "allergies": ["gluten"], "avoid_additives": ["INS 621"]}).json()
    member_id = member["id"]
    check("family member created", member["name"] == "João" and member["avoid_additives"] == ["INS 621"], str(member))
    api("POST", "/premium/family/", token=u1["token"], expected=400, json_body={"goal": "x"})
    patched_member = api("PATCH", f"/premium/family/{member_id}/", token=u1["token"], expected=200, json_body={"name": "João Pedro", "goal": "weight_loss"}).json()
    check("family member patched", patched_member["name"] == "João Pedro" and patched_member["goal"] == "weight_loss", str(patched_member))
    temp_member = api("POST", "/premium/family/", token=u1["token"], expected=201, json_body={"name": "Temp"}).json()
    api("DELETE", f"/premium/family/{temp_member['id']}/", token=u1["token"], expected=204)
    api("DELETE", f"/premium/family/{temp_member['id']}/", token=u1["token"], expected=404)
    family_product = api("GET", f"/products/{product_a_id}/family/", token=u1["token"], expected=200).json()
    check("family product evaluation", family_product["members"][0]["member"]["id"] == member_id and family_product["members"][0]["safety"]["status"] == "alert", str(family_product)[:250])
    premium_alts = api("GET", f"/products/{product_a_id}/alternatives/?filter=more_protein", token=u1["token"], expected=200).json()["results"]
    check("premium alternatives filter", [a["id"] for a in premium_alts] == [product_better_id], str(premium_alts)[:180])
    api("GET", f"/products/{product_a_id}/alternatives/?filter=does_not_exist", token=u1["token"], expected=400)

    # Rescan for insights/badges
    api("GET", "/products/barcode/7891234567890/", token=u1["token"], expected=200)
    api("GET", "/products/barcode/7891234567891/", token=u1["token"], expected=200)
    insights = api("GET", "/premium/insights/?period=week", token=u1["token"], expected=200).json()
    check("insights week", insights["period"] == "week" and insights["scans_count"] >= 2 and insights["average_quality"] is not None and insights["best_product"]["name"] == "Integral Melhor", str(insights)[:250])
    api("GET", "/premium/insights/?period=month", token=u1["token"], expected=200)
    api("GET", "/premium/insights/?period=year", token=u1["token"], expected=400)

    pack = OfflinePack.objects.create(slug="catalog", name="Catálogo Kume", description="Pacote base")
    pack_v1 = build_pack_release(pack)
    check("offline pack v1 built", pack_v1.version == 1 and pack_v1.product_count == 2, f"v{pack_v1.version} count={pack_v1.product_count}")
    manifest = api("GET", "/premium/offline/manifest/", token=u1["token"], expected=200).json()["packs"]
    check("offline manifest", manifest[0]["latest_version"] == 1 and manifest[0]["product_count"] == 2 and manifest[0]["size_bytes"] > 0, str(manifest)[:250])
    full_pack = api("GET", f"/premium/offline/packs/{pack.id}/", token=u1["token"], expected=200)
    check("offline download gzip full", full_pack.headers.get("content-type") == "application/gzip" and full_pack.headers.get("x-kume-pack-full") == "true", str(full_pack.headers.get("content-type")))
    lines = gzip.decompress(full_pack.content).decode().splitlines()
    meta_line = json.loads(lines[0])
    check("offline pack content", meta_line["full"] is True and meta_line["to_version"] == 1 and len(lines) == 3, f"lines={len(lines)} meta={meta_line}")
    since_future = api("GET", f"/premium/offline/packs/{pack.id}/?since=1", token=u1["token"], expected=200)
    check("offline since latest is empty delta", len(gzip.decompress(since_future.content).decode().splitlines()) == 1, "")
    api("GET", f"/premium/offline/packs/{pack.id}/?since=abc", token=u1["token"], expected=400)

    section("Requests and submissions (real worker + fake AI)")
    barcode_b, barcode_c, barcode_d, barcode_f = "7890000000201", "7890000000202", "7890000000203", "7890000000204"
    req_b = api("POST", "/requests/", token=u1["token"], expected=201, json_body={"barcode": barcode_b}).json()
    check("request created 201", req_b["status"] == "queued" and req_b["demand_count"] == 1 and req_b["already_queued"] is False, str(req_b))
    req_b_again = api("POST", "/requests/", token=u1["token"], expected=200, json_body={"barcode": barcode_b}).json()
    check("request repeat 200 already_queued", req_b_again["code"] == "already_queued" and req_b_again["demand_count"] == 1 and "A equipe já foi informada" in req_b_again["detail"], str(req_b_again))
    req_u2 = api("POST", "/requests/", token=u2["token"], expected=200, json_body={"barcode": barcode_b}).json()
    check("second user request increments demand", req_u2["demand_count"] == 2, str(req_u2))
    api("DELETE", f"/requests/{barcode_b}/subscribe/", token=u2["token"], expected=204)
    api("POST", f"/requests/{barcode_b}/subscribe/", token=u2["token"], expected=201)
    existing_req = api("POST", "/requests/", token=u1["token"], expected=200, json_body={"barcode": "7891234567890"}).json()
    check("request existing product", existing_req.get("code") == "PRODUCT_ALREADY_EXISTS" and existing_req.get("product_id") == product_a_id, str(existing_req))
    api("POST", "/requests/", token=u1["token"], expected=400, json_body={"barcode": "123"})

    sub_b = upload_and_submit(u1["token"], barcode_b)
    sub_b_id = sub_b.get("id")
    check("submission B created", bool(sub_b_id) and sub_b.get("status") == "in_review", str(sub_b)[:200])
    listing = api("GET", "/submissions/?status=in_review&page=1", token=u1["token"], expected=200).json()
    check("my submissions filter", listing["count"] >= 1 and any(i["id"] == sub_b_id for i in listing["results"]), str(listing)[:200])
    api("GET", "/submissions/?status=invalid", token=u1["token"], expected=400)

    # Corrections: novice forbidden, reviewer (collaborator+) allowed.
    api("POST", "/submissions/corrections/", token=u1["token"], expected=403, json_body={"product_id": product_a_id, "fields": {"name": "X"}})
    correction_resp = api("POST", "/submissions/corrections/", token=u2["token"], expected=201, json_body={"product_id": product_a_id, "fields": {"name": "Club Social Corrigido"}, "note": "Teste E2E"}).json()
    check("collaborator correction created", correction_resp["status"] == "pending" and correction_resp["fields"]["name"] == "Club Social Corrigido", str(correction_resp))
    api("POST", "/submissions/corrections/", token=u2["token"], expected=400, json_body={"product_id": product_a_id})
    api("POST", "/submissions/corrections/", token=u2["token"], expected=404, json_body={"product_id": str(uuid.uuid4()), "fields": {"name": "X"}})

    # Review queue permissions + reviewer confirm.
    api("GET", "/gamification/review/queue/", token=u1["token"], expected=403)
    queue = api("GET", "/gamification/review/queue/", token=u2["token"], expected=200).json()
    check("review queue contains submission B", queue["count"] == 1 and queue["results"][0]["id"] == sub_b_id, str(queue)[:250])
    confirmed = api("POST", f"/gamification/review/{sub_b_id}/", token=u2["token"], expected=200, json_body={"decision": "confirm", "note": "Conferido"}).json()
    product_b_id = confirmed.get("product_id")
    check("reviewer confirm publishes product", confirmed["status"] == "approved" and bool(product_b_id), str(confirmed)[:200])
    repeat_confirm = api("POST", f"/gamification/review/{sub_b_id}/", token=u2["token"], expected=409, json_body={"decision": "confirm"})
    check("review after decision 409", repeat_confirm.json().get("code") == "CONFLICT", repeat_confirm.text[:120])
    product_b = Product.objects.get(pk=product_b_id)
    check("published product source Kume", product_b.source_name == "Kume" and product_b.barcode == barcode_b, product_b.source_name)
    public_b = api("GET", f"/products/barcode/{barcode_b}/", expected=200).json()
    check("public barcode resolves approved product", public_b["id"] == product_b_id and "for_you" not in public_b, str(public_b)[:180])
    requests_list = api("GET", "/admin/requests/?sort=demand", token=u3["token"], expected=200).json()
    req_row = next((row for row in requests_list["results"] if row["barcode"] == barcode_b), None)
    check("request fulfilled after approval", req_row is not None and req_row["status"] == "fulfilled" and req_row["fulfilled_product_id"] == product_b_id and req_row["demand_count"] == 2, str(req_row))

    section("Notifications and points after approval")
    inbox = api("GET", "/messenger/notifications/?page=1", token=u1["token"], expected=200).json()
    types = {n["type"] for n in inbox["results"]}
    check("inbox has product_available + submission_approved", {"product_available", "submission_approved"} <= types, f"types={types}")
    first_id = inbox["results"][0]["id"]
    read_one = api("POST", "/messenger/notifications/read/", token=u1["token"], expected=200, json_body={"ids": [first_id]}).json()
    check("mark one notification read", read_one["updated"] == 1, str(read_one))
    read_all = api("POST", "/messenger/notifications/read/", token=u1["token"], expected=200, json_body={}).json()
    check("mark remaining notifications read", read_all["updated"] == inbox["count"] - 1, str(read_all))
    inbox_after = api("GET", "/messenger/notifications/?page=1", token=u1["token"], expected=200).json()
    check("all notifications read", all(n["read_at"] for n in inbox_after["results"]), str(inbox_after)[:180])

    me_u1 = api("GET", "/gamification/me/", token=u1["token"], expected=200).json()
    check("submitter points after approval", me_u1["points"] == 100 and me_u1["level"]["code"] == "colaborador" and me_u1["approved"] == 1, str(me_u1)[:250])
    me_u2 = api("GET", "/gamification/me/", token=u2["token"], expected=200).json()
    check("reviewer points after review", me_u2["points"] == 620 and me_u2["level"]["code"] == "revisor" and me_u2["reviewer"] is True, str(me_u2)[:250])
    ledger = api("GET", "/ledger/history/?page=1", token=u1["token"], expected=200).json()
    check("ledger history approved only", ledger["total_points"] == 100 and ledger["count"] == 1 and ledger["results"][0]["source"] == "submission_approved", str(ledger)[:250])
    badges = api("GET", "/gamification/badges/", token=u1["token"], expected=200).json()["badges"]
    by_code = {b["code"]: b for b in badges}
    check("badges unlocked", by_code["scanner_e2e"]["unlocked"] is True and by_code["first_approved"]["unlocked"] is True, str(badges)[:250])

    section("Admin submission approve/reject + product patch + sanction")
    api("GET", "/admin/requests/", token=u1["token"], expected=403)
    api("GET", f"/admin/submissions/{sub_b_id}/", token=u1["token"], expected=403)
    sub_c = upload_and_submit(u1["token"], barcode_c)
    sub_c_id = sub_c.get("id")
    detail_c = api("GET", f"/admin/submissions/{sub_c_id}/", token=u3["token"], expected=200).json()
    check("admin submission detail", detail_c["id"] == sub_c_id and detail_c["user"]["email"] == u1["email"] and len(detail_c["photos"]) == 1 and "extraction" in detail_c, str(detail_c)[:250])
    api("GET", f"/admin/submissions/{uuid.uuid4()}/", token=u3["token"], expected=404)
    approved_c = api(
        "POST",
        f"/admin/submissions/{sub_c_id}/approve/",
        token=u3["token"],
        expected=200,
        json_body={"overrides": {"name": "Produto Admin Aprovado", "attributes": {"nutriscore_grade": "b", "nova_group": 2}}},
    ).json()
    product_c_id = approved_c.get("product_id")
    check("admin approve publishes override name", approved_c["status"] == "approved" and Product.objects.get(pk=product_c_id).name == "Produto Admin Aprovado", str(approved_c)[:200])
    product_c_payload = api("GET", f"/products/barcode/{barcode_c}/", expected=200).json()
    check("admin approved product quality", product_c_payload["quality"]["score"] == 75 and product_c_payload["quality"]["label"] == "good", str(product_c_payload.get("quality")))
    approved_c_again = api("POST", f"/admin/submissions/{sub_c_id}/approve/", token=u3["token"], expected=200, json_body={})
    check("admin approve idempotent", approved_c_again.json()["status"] == "approved")
    me_u1_after_c = api("GET", "/gamification/me/", token=u1["token"], expected=200).json()
    check("points not duplicated on second approve", me_u1_after_c["points"] == 200 and me_u1_after_c["approved"] == 2, str(me_u1_after_c)[:200])

    sub_d = upload_and_submit(u1["token"], barcode_d)
    sub_d_id = sub_d.get("id")
    api("POST", f"/admin/submissions/{sub_d_id}/reject/", token=u3["token"], expected=400, json_body={})
    rejected_d = api("POST", f"/admin/submissions/{sub_d_id}/reject/", token=u3["token"], expected=200, json_body={"reason": "Dados divergentes da foto"}).json()
    check("admin reject", rejected_d["status"] == "rejected" and rejected_d["rejection_reason"] == "Dados divergentes da foto", str(rejected_d)[:180])
    api("GET", f"/products/barcode/{barcode_d}/", expected=404)

    # Reviewer cannot review own submission
    sub_f = upload_and_submit(u2["token"], barcode_f)
    sub_f_id = sub_f.get("id")
    own_conflict = api("POST", f"/gamification/review/{sub_f_id}/", token=u2["token"], expected=403, json_body={"decision": "confirm"})
    check("own submission review forbidden", own_conflict.json().get("code") == "FORBIDDEN", own_conflict.text[:120])
    queue_after_f = api("GET", "/gamification/review/queue/", token=u2["token"], expected=200).json()
    check("own submission not in queue", all(item["id"] != sub_f_id for item in queue_after_f["results"]), "")
    api("POST", f"/admin/submissions/{sub_f_id}/reject/", token=u3["token"], expected=200, json_body={"reason": "Auto-submissão de teste"})

    old_slug = product_a.slug
    patched = api(
        "PATCH",
        f"/admin/products/{product_a_id}/",
        token=u3["token"],
        expected=200,
        json_body={
            "name": "Club Social Integral Premium",
            "brand": "Club Social",
            "attributes": {"nutriscore_grade": "a", "nova_group": 1},
            "additives": ["INS 621"],
            "allergens_present": ["Gluten"],
        },
    ).json()
    check("admin patch product recalculates quality", patched["name"] == "Club Social Integral Premium" and patched["quality"] == {"score": 88, "label": "excellent"} and patched["allergens_present"] == ["gluten"], str(patched)[:300])
    product_a.refresh_from_db()
    check("admin patch updates slug/alias/audit", product_a.slug != old_slug and ProductSlugAlias.objects.filter(product_id=product_a.id, slug=old_slug).exists() and AuditLog.objects.filter(action="product.updated", target_id=product_a_id).exists(), f"slug={product_a.slug} old={old_slug}")
    api("PATCH", f"/admin/products/{product_a_id}/", token=u3["token"], expected=400, json_body={"barcode": "123"})
    api("PATCH", f"/admin/products/{product_a_id}/", token=u3["token"], expected=400, json_body={})
    api("PATCH", "/admin/products/00000000-0000-0000-0000-000000000000/", token=u3["token"], expected=404, json_body={"name": "X"})

    # League after approvals (u1=200, u2=620, u3=20 from approving C)
    l1 = api("GET", "/gamification/league/", token=u1["token"], expected=200).json()
    api("GET", "/gamification/league/", token=u2["token"], expected=200)
    l3 = api("GET", "/gamification/league/", token=u3["token"], expected=200).json()
    l1 = api("GET", "/gamification/league/", token=u1["token"], expected=200).json()
    l2 = api("GET", "/gamification/league/", token=u2["token"], expected=200).json()
    check(
        "league ranking and zones",
        [r["points"] for r in l3["ranking"]] == [620, 200, 20]
        and [r["zone"] for r in l3["ranking"]] == ["promotion", "safe", "demotion"]
        and l1["me"]["rank"] == 2
        and l2["me"]["rank"] == 1
        and l3["me"]["rank"] == 3
        and l3["me"]["points"] == 20,
        str(l3)[:400],
    )

    # Sanction reviewer
    invalid_sanction = api("POST", f"/admin/users/{u2_id}/sanction/", token=u3["token"], expected=400, json_body={"type": "other", "reason": "x"})
    check("invalid sanction type", invalid_sanction.json().get("code") == "VALIDATION_ERROR", invalid_sanction.text[:120])
    sanctioned = api("POST", f"/admin/users/{u2_id}/sanction/", token=u3["token"], expected=200, json_body={"type": "spam", "reason": "Teste E2E"}).json()
    check("sanction applied", sanctioned["review_suspended"] is True and "spam" in sanctioned["reason"], str(sanctioned))
    blocked_reviewer = api("GET", "/gamification/review/queue/", token=u2["token"], expected=403)
    check("sanctioned reviewer blocked", blocked_reviewer.json().get("code") == "LEVEL_REQUIRED", blocked_reviewer.text[:120])
    api("POST", f"/admin/users/{uuid.uuid4()}/sanction/", token=u3["token"], expected=404, json_body={"type": "spam", "reason": "x"})

    section("Offline delta after catalog changes")
    pack_v2 = build_pack_release(pack)
    check("pack v2 built", pack_v2.version == 2 and pack_v2.product_count == 4, f"v{pack_v2.version} count={pack_v2.product_count}")
    manifest2 = api("GET", "/premium/offline/manifest/", token=u1["token"], expected=200).json()["packs"][0]
    check("manifest reflects v2", manifest2["latest_version"] == 2 and manifest2["product_count"] == 4, str(manifest2)[:200])
    delta = api("GET", f"/premium/offline/packs/{pack.id}/?since=1", token=u1["token"], expected=200)
    check("delta headers", delta.headers.get("x-kume-pack-version") == "2" and delta.headers.get("x-kume-pack-full") == "false", str(delta.headers.get("x-kume-pack-full")))
    delta_lines = [json.loads(line) for line in gzip.decompress(delta.content).decode().splitlines()]
    delta_ids = {line.get("data", {}).get("id") for line in delta_lines if line.get("type") == "product"}
    check("delta contains new and updated products only", len(delta_lines) >= 3 and {product_b_id, product_c_id} <= delta_ids and product_better_id not in delta_ids, f"lines={len(delta_lines)} ids={len(delta_ids)} meta={delta_lines[0]}")
    share_b = api("GET", f"/share/products/{product_b_id}/", expected=200).json()
    check("share approved submission product", share_b["id"] == product_b_id and "for_you" not in share_b, str(share_b)[:160])

    section("Delete account (real Firebase deletion)")
    delete_resp = api("DELETE", "/users/delete", token=u1["token"], expected=204)
    check("delete account returns 204", delete_resp.status_code == 204, str(delete_resp.status_code))
    check("kume user removed", not User.objects.filter(pk=u1_id).exists(), "user still in DB")
    try:
        auth.get_user(u1["uid"])
        check("firebase user removed", False, "firebase user still exists")
    except auth.UserNotFoundError:
        check("firebase user removed", True)
    after_delete_profile = HTTP.get("/users/profile/", headers={"Authorization": f"Bearer {u1['token']}"})
    check("deleted user token rejected on profile", after_delete_profile.status_code == 401, f"got {after_delete_profile.status_code}")
    after_delete_login = HTTP.get("/users/login/", headers={"Authorization": f"Bearer {u1['token']}"})
    check("deleted user login no longer 200", after_delete_login.status_code in (401, 404), f"got {after_delete_login.status_code}")
    check("account deletion cascaded user data", not User.objects.filter(pk=u1_id).exists(), "")

    return 0


if __name__ == "__main__":
    exit_code = 1
    try:
        exit_code = main()
    except Exception:
        traceback.print_exc()
        FAILED.append("unhandled exception in e2e script")
    finally:
        cleanup_firebase_users()
        print(f"\n=== RESULT === passed={PASSED} failed={len(FAILED)}")
        for failure in FAILED:
            print("FAILED:", failure)
        sys.exit(exit_code if not FAILED else 1)
