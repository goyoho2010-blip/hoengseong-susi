"""배포 산출물 도우미 테스트 — 토큰·비번 발급, Supabase 시드 SQL."""

from __future__ import annotations

import re

import auth
import parsing
import seed
from conftest import EXPECTED_APPS, EXPECTED_STUDENTS


def test_issue_credentials(parsed_dummy):
    creds = seed.issue_credentials(parsed_dummy)
    assert len(creds) == EXPECTED_STUDENTS
    assert [c["student_id"] for c in creds] == [s["id"] for s in parsed_dummy.students]
    for c in creds:
        assert re.fullmatch(r"[0-9a-f]{16}", c["token"])
        assert re.fullmatch(r"\d{4}", c["password"])
        assert auth.is_wellformed_password(c["password"])
        assert c["password"] not in (c["password_hash"], c["password_salt"])
        assert auth.verify_password(c["password"], c["password_salt"], c["password_hash"], c["password_iter"])
    assert len({c["token"] for c in creds}) == EXPECTED_STUDENTS
    assert len({c["password"] for c in creds}) == EXPECTED_STUDENTS
    rows = seed.distribution_rows(creds)
    assert set(rows[0]) == {"seq", "school", "name", "token", "password"}
    # 원문 비번이 배포표 행에만 들어간다(학생 행에는 해시만)
    assert "password" not in parsed_dummy.students[0]


def test_issue_credentials_collision_retry(parsed_dummy):
    counter = {"t": 0, "p": 0}

    def tok():
        counter["t"] += 1
        return "aaaa" if counter["t"] == 1 else f"{counter['t']:016x}"

    letters = "ABCDEFGH"

    def pw():
        counter["p"] += 1
        return "AAA" + letters[(counter["p"] - 1) % len(letters)] * 3

    creds = seed.issue_credentials(parsed_dummy, token_factory=tok, password_factory=pw)
    assert len({c["token"] for c in creds}) == EXPECTED_STUDENTS
    assert len({c["password"] for c in creds}) == EXPECTED_STUDENTS


def test_build_seed_sql(parsed_dummy):
    creds = seed.issue_credentials(parsed_dummy)
    sql = seed.build_seed_sql(parsed_dummy, creds, created_at="2026-12-27T14:00:00+09:00")
    assert sql.startswith("-- 2027학년도")
    assert "begin;" in sql and sql.rstrip().endswith("as applications;  -- 기대값: 5 / 15") or "-- 기대값" in sql
    assert "insert into susi_2027_students" in sql
    assert "insert into susi_2027_applications" in sql
    assert "on conflict (id) do nothing;" in sql
    assert sql.count("on conflict (id) do nothing;") == 2
    assert "susi_2027_students" in sql and "susi_2027_applications" in sql
    # 학생 5 + 지원 15 행
    assert len(re.findall(r"^  \('s\d\d', ", sql, flags=re.M)) == EXPECTED_STUDENTS
    assert len(re.findall(r"^  \('a\d{3}', ", sql, flags=re.M)) == EXPECTED_APPS
    # 비밀번호 원문은 SQL에 절대 없다 — 해시·솔트만
    for c in creds:
        assert c["password"] not in sql
        assert c["password_hash"] in sql and c["password_salt"] in sql
        assert c["token"] in sql
    # 상태 코드 정규화
    assert "'extra'" in sql and "'wait'" in sql and "'fail'" in sql and "'pass'" in sql
    assert "'예비그룹b'" in sql
    assert "null" in sql  # 등급 없는 줄
    assert "2026-12-27T14:00:00+09:00" in sql


def test_build_seed_sql_escapes_quotes():
    parsed = parsing.ParsedData(
        students=[{"id": "s01", "seq": 1, "school": "O'Neil고", "name": "김 '테스트'", "cohort": "재학생"}],
        applications=[],
    )
    creds = [
        {
            "student_id": "s01",
            "token": "0123456789abcdef",
            "password": "ABCD23",
            "password_salt": "aa",
            "password_hash": "bb",
            "password_iter": 120000,
        }
    ]
    sql = seed.build_seed_sql(parsed, creds)
    assert "'O''Neil고'" in sql
    assert "'김 ''테스트'''" in sql
    # 값 목록은 한 줄에 하나씩 / 지원 건이 없으면 지원 건 insert 문장을 만들지 않는다
    assert "insert into susi_2027_students" in sql
    assert "insert into susi_2027_applications" not in sql
    assert "begin;" in sql and "commit;" in sql


def test_build_seed_sql_requires_credentials(parsed_dummy):
    creds = seed.issue_credentials(parsed_dummy)[:-1]
    try:
        seed.build_seed_sql(parsed_dummy, creds)
        raise AssertionError("누락된 학생이 있으면 ValueError 가 나야 한다")
    except ValueError as exc:
        assert "s05" in str(exc)
