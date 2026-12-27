"""배포 산출물 도우미 — 학생별 토큰·초기 비번 발급과 Supabase 시드 SQL 만들기.

실제 학생 데이터가 들어간 산출물(시드 SQL·배포표)은 저장소 밖(`downloads/` 등)에만 만든다.
이 모듈은 데이터를 담지 않은 순수 함수만 제공한다(테스트는 더미 데이터).
"""

from __future__ import annotations

import secrets
from typing import Any, Callable, Iterable

import auth
import clock
import parsing


def issue_credentials(
    parsed: parsing.ParsedData,
    *,
    token_factory: Callable[[], str] | None = None,
    password_factory: Callable[[], str] | None = None,
) -> list[dict]:
    """학생마다 고유 토큰(16자리 hex)과 초기 비번(6자리, 혼동 문자 제외)을 발급한다.

    돌려주는 각 항목: student_id, seq, school, name, cohort, token, password,
                     password_salt, password_hash, password_iter
    """
    make_token = token_factory or (lambda: auth.generate_token())
    make_password = password_factory or (lambda: auth.generate_password())
    used_tokens: set[str] = set()
    used_passwords: set[str] = set()
    out: list[dict] = []
    for s in parsed.students:
        token = make_token()
        guard = 0
        while token in used_tokens and guard < 50:
            token = make_token()
            guard += 1
        if token in used_tokens:
            raise ValueError("고유 토큰을 만들지 못했습니다.")
        used_tokens.add(token)

        password = make_password()
        guard = 0
        while password in used_passwords and guard < 50:
            password = make_password()
            guard += 1
        if password in used_passwords:
            raise ValueError("고유 비밀번호를 만들지 못했습니다.")
        used_passwords.add(password)

        salt_hex, hash_hex, iterations = auth.hash_password(password)
        out.append(
            {
                "student_id": s["id"],
                "seq": s["seq"],
                "school": s["school"],
                "name": s["name"],
                "cohort": s.get("cohort") or parsing.COHORT_CURRENT,
                "token": token,
                "password": password,
                "password_salt": salt_hex,
                "password_hash": hash_hex,
                "password_iter": iterations,
            }
        )
    return out


def distribution_rows(credentials: Iterable[dict]) -> list[dict]:
    """배포표 엑셀에 넣을 행(비번 원문 포함 — 로컬 파일 전용)."""
    return [
        {
            "seq": c["seq"],
            "school": c["school"],
            "name": c["name"],
            "token": c["token"],
            "password": c["password"],
        }
        for c in credentials
    ]


def _q(value: Any) -> str:
    """SQL 문자열 리터럴(작은따옴표 이중화). None → null."""
    if value is None:
        return "null"
    s = str(value).replace("\x00", "").replace("'", "''")
    return f"'{s}'"


def _num(value: Any) -> str:
    if value is None or value == "":
        return "null"
    try:
        return repr(float(value))
    except (TypeError, ValueError):
        return "null"


def build_seed_sql(
    parsed: parsing.ParsedData,
    credentials: list[dict],
    *,
    created_at: str | None = None,
) -> str:
    """`supabase/001_schema.sql` 실행 뒤 붙여넣는 시드 SQL(학생·지원 건)."""
    stamp = created_at or clock.now_iso()
    cred_by_id = {c["student_id"]: c for c in credentials}
    missing = [s["id"] for s in parsed.students if s["id"] not in cred_by_id]
    if missing:
        raise ValueError("토큰·비번이 없는 학생이 있습니다: " + ", ".join(missing))

    lines: list[str] = []
    lines.append("-- 2027학년도 횡성인재육성관 수시 결과 입력 — Supabase 시드 SQL (로컬 전용 · GitHub 미포함)")
    lines.append("-- 실행 순서: ① supabase/001_schema.sql  →  ② 이 파일 전체를 Supabase SQL Editor에 붙여넣고 실행")
    lines.append(f"-- · 학생 {len(parsed.students)}명 · 지원 {len(parsed.applications)}건 · 생성 기준 {clock.fmt_full(stamp)} (한국 시각)")
    lines.append("-- · 비밀번호는 원문 없이 솔트 해시(PBKDF2-HMAC-SHA256)로만 들어갑니다.")
    lines.append("-- · 이미 있는 행은 건드리지 않습니다(on conflict (id) do nothing) — 여러 번 실행해도 안전합니다.")
    lines.append("-- · 상태 코드: '' 미입력 / pass 합격 / extra 추합 / wait 예비 / fail 불합격")
    lines.append("--   최종등록 코드: '' 미정 / enroll 최종등록 / decline 등록포기")
    lines.append("-- ---------------------------------------------------------------------------")
    lines.append("begin;")
    lines.append("")
    if parsed.students:
        lines.append("-- 1) 학생")
        lines.append(
            "insert into susi_2027_students "
            "(id, seq, school, name, cohort, token, password_salt, password_hash, password_iter, "
            "active, request_memo, last_login_at, created_at, updated_at)"
        )
        lines.append("values")
        student_rows: list[str] = []
        for s in parsed.students:
            c = cred_by_id[s["id"]]
            student_rows.append(
                "  ("
                + ", ".join(
                    [
                        _q(s["id"]),
                        str(int(s["seq"])),
                        _q(s["school"]),
                        _q(s["name"]),
                        _q(s.get("cohort") or parsing.COHORT_CURRENT),
                        _q(c["token"]),
                        _q(c["password_salt"]),
                        _q(c["password_hash"]),
                        str(int(c.get("password_iter") or auth.PBKDF2_ITERATIONS)),
                        "true",
                        _q(""),
                        "null",
                        _q(stamp),
                        _q(stamp),
                    ]
                )
                + ")"
            )
        lines.append(",\n".join(student_rows))
        lines.append("on conflict (id) do nothing;")
        lines.append("")
    if parsed.applications:
        lines.append("-- 2) 지원 건")
        lines.append(
            "insert into susi_2027_applications "
            "(id, student_id, sort_order, grade, university, track, department, status, waitlist_no, "
            "final_enroll, updated_at, created_at)"
        )
        lines.append("values")
        app_rows: list[str] = []
        for a in parsed.applications:
            app_rows.append(
                "  ("
                + ", ".join(
                    [
                        _q(a["id"]),
                        _q(a["student_id"]),
                        str(int(a.get("sort_order") or 0)),
                        _num(a.get("grade")),
                        _q(a.get("university") or ""),
                        _q(a.get("track") or ""),
                        _q(a.get("department") or ""),
                        _q(a.get("status") or parsing.STATUS_NONE),
                        _q(a.get("waitlist_no") or ""),
                        _q(a.get("final_enroll") or parsing.FINAL_NONE),
                        "null",
                        _q(stamp),
                    ]
                )
                + ")"
            )
        lines.append(",\n".join(app_rows))
        lines.append("on conflict (id) do nothing;")
        lines.append("")
    lines.append("commit;")
    lines.append("")
    lines.append("-- 실행 후 확인용(주석을 풀고 실행해도 됩니다):")
    lines.append("-- select (select count(*) from susi_2027_students) as students,")
    lines.append(f"--        (select count(*) from susi_2027_applications) as applications;  -- 기대값: {len(parsed.students)} / {len(parsed.applications)}")
    return "\n".join(lines) + "\n"
