"""Supabase 스키마(001_schema.sql) 정적 점검 — 테이블 이름·RLS·권한."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = (ROOT / "supabase" / "001_schema.sql").read_text(encoding="utf-8")


def _strip_comments(sql: str) -> str:
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())


CODE = _strip_comments(SCHEMA)
LOWER = CODE.lower()


def test_tables_and_prefix_only():
    assert "create table if not exists public.susi_2027_students" in LOWER
    assert "create table if not exists public.susi_2027_applications" in LOWER
    found = set(re.findall(r"create table if not exists\s+(?:public\.)?([a-z0-9_]+)", LOWER))
    assert found == {"susi_2027_students", "susi_2027_applications"}
    # 기존 9to10 테이블은 건드리지 않는다
    for forbidden in ("study_students", "study_week_plans", "study_bottles"):
        assert forbidden not in LOWER


def test_required_columns_and_constraints():
    for token in (
        "token          text not null unique",
        "password_salt",
        "password_hash",
        "password_iter",
        "active",
        "request_memo",
        "last_login_at",
        "grade",
        "university",
        "track",
        "department",
        "waitlist_no",
        "final_enroll",
        "updated_at",
    ):
        assert token.lower() in LOWER, token
    assert "check (status in ('', 'pass', 'extra', 'wait', 'fail'))" in LOWER
    assert "check (final_enroll in ('', 'enroll', 'decline'))" in LOWER
    assert "references public.susi_2027_students(id) on delete cascade" in LOWER


def test_rls_enabled_without_anon_policies():
    assert "alter table public.susi_2027_students     enable row level security" in LOWER
    assert "alter table public.susi_2027_applications enable row level security" in LOWER
    # anon/authenticated 용 정책을 만들지 않는다(only drops, no create policy)
    assert "create policy" not in LOWER
    assert "drop policy if exists" in LOWER


def test_anon_revoked_service_role_granted():
    assert "revoke all on table public.susi_2027_students     from public" in LOWER
    assert "revoke all on table public.susi_2027_applications from public" in LOWER
    assert "from anon, authenticated" in LOWER
    assert "grant select, insert, update, delete on table public.susi_2027_students     to service_role" in LOWER
    assert "grant select, insert, update, delete on table public.susi_2027_applications to service_role" in LOWER
    # anon 에게 grant 하는 문장이 실행 코드에 없어야 한다(주석의 예시는 제외)
    assert not re.search(r"grant[^;]*to\s+anon", LOWER)
    assert not re.search(r"grant[^;]*to\s+authenticated", LOWER)


def test_idempotent_sql():
    assert LOWER.count("create table if not exists") == 2
    assert "create index if not exists" in LOWER
    assert SCHEMA.count(";") >= 10
