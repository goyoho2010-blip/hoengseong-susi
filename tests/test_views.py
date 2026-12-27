"""화면 순수 함수 테스트 — 로그인 시도, HTML 이스케이프, 대학별 등급 미노출, 원장님 필터·정렬·요약."""

from __future__ import annotations

import json

import pytest

import admin_view
import auth
import parsing
import student_view
from conftest import EXPECTED_APPS, EXPECTED_STUDENTS


# ── 학생 로그인 ────────────────────────────────────────────────────────────
def _make_student(store, seq=1, school="가람고", name="홍길동", password="AB23CD"):
    public, pw = store.create_student(seq=seq, school=school, name=name, password=password)
    return public, pw


def test_attempt_login_success_and_failure(tmp_path):
    import db

    store = db.Store(data_path=tmp_path / "t.sqlite")
    public, pw = _make_student(store)
    now = [100.0]
    lim = auth.LoginLimiter(clock=lambda: now[0])

    # 빈 칸은 실패 횟수에 넣지 않는다
    out = student_view.attempt_login(store, public["token"], "", "", "", lim)
    assert not out.ok and "모두 입력" in out.message
    assert lim.remaining_attempts(student_view._token_key(public["token"])) == 5

    # 학교는 '가람고등학교', 이름은 띄어쓰기, 비번은 소문자여도 통한다
    ok = student_view.attempt_login(store, public["token"], "가람고등학교", " 홍 길동 ", "ab23cd", lim)
    assert ok.ok and ok.student and ok.student["id"] == public["id"]
    assert ok.student["name"] == "홍길동" and ok.student["school"] == "가람고"
    for secret in ("password_hash", "password_salt", "password_iter"):
        assert secret not in ok.student
    assert store.get_student(public["id"])["last_login_at"]  # 접속 기록

    # 틀린 비번 → 남은 시도 감소, 메시지에 어떤 항목이 틀렸는지 알려 주지 않는다
    bad = student_view.attempt_login(store, public["token"], "가람고", "홍길동", "WRONG2", lim)
    assert not bad.ok and bad.remaining == 4 and "남은 시도 4회" in bad.message
    assert "비밀번호가" not in bad.message or "학교·이름·비밀번호가 맞지 않거나" in bad.message

    # 없는 토큰도 같은 말
    unknown = student_view.attempt_login(store, "deadbeefdeadbeef", "가람고", "홍길동", pw, lim)
    assert not unknown.ok and unknown.remaining == 4


def test_attempt_login_locks_after_five(tmp_path):
    import db

    store = db.Store(data_path=tmp_path / "t.sqlite")
    public, _ = _make_student(store)
    now = [0.0]
    lim = auth.LoginLimiter(clock=lambda: now[0])
    for i in range(4):
        out = student_view.attempt_login(store, public["token"], "가람고", "홍길동", "WRONG2", lim)
        assert not out.ok and out.remaining == 4 - i
    fifth = student_view.attempt_login(store, public["token"], "가람고", "홍길동", "WRONG2", lim)
    assert not fifth.ok and fifth.remaining == 0 and fifth.locked_seconds > 0
    # 잠긴 동안에는 맞는 비번도 거부
    locked = student_view.attempt_login(store, public["token"], "가람고", "홍길동", "AB23CD", lim)
    assert not locked.ok and locked.locked_seconds > 0 and "잠" in locked.message
    # 15분 뒤에는 다시 통한다
    now[0] += 901
    after = student_view.attempt_login(store, public["token"], "가람고", "홍길동", "AB23CD", lim)
    assert after.ok


def test_attempt_login_rejects_inactive(tmp_path):
    import db

    store = db.Store(data_path=tmp_path / "t.sqlite")
    public, _ = _make_student(store)
    store.set_active(public["id"], False)
    lim = auth.LoginLimiter()
    out = student_view.attempt_login(store, public["token"], "가람고", "홍길동", "AB23CD", lim)
    assert not out.ok


# ── HTML·등급 미노출 ───────────────────────────────────────────────────────
def test_student_html_escapes(seeded_store):
    store, _ = seeded_store
    apps = store.list_student_applications("s01")
    assert apps
    evil = dict(apps[0], university='<b>가나대</b>', track='<script>alert(1)</script>', department='"&<>', waitlist_no="")

    html_card = student_view.app_card_html(evil)
    assert "<script>" not in html_card and "&lt;script&gt;" in html_card
    assert "<b>가나대</b>" not in html_card and "&lt;b&gt;가나대&lt;/b&gt;" in html_card

    header = student_view.student_header_html({"name": "<i>홍길동</i>", "school": "가&람고"}, 5, 2)
    assert "<i>" not in header and "&lt;i&gt;홍길동&lt;/i&gt;" in header and "가&amp;람고" in header
    assert "5건" in header and "2건" in header

    login = student_view.login_hero_html()
    assert "개인 비밀번호" in login


def test_student_view_never_receives_or_renders_grade(seeded_store):
    store, _ = seeded_store
    apps = store.list_student_applications("s01")
    full = [a for a in store.list_all_applications() if a["student_id"] == "s01"]
    grades = {f"{float(a['grade']):.2f}" for a in full if a["grade"] is not None}
    assert grades  # 더미 데이터에 등급이 있다
    assert all("grade" not in a for a in apps)
    rendered = "".join(student_view.app_card_html(a) for a in apps)
    rendered += student_view.student_header_html(store.get_student("s01"), len(apps), 3)
    assert "등급" not in rendered
    for g in grades:
        assert g not in rendered  # 예: 2.48 같은 숫자가 화면 HTML에 없다
    assert "grade" not in json.dumps(apps, ensure_ascii=False)


def test_student_view_source_has_no_grade_lookups():
    """학생 화면 모듈은 grade/대학별 등급 데이터를 다루는 코드가 없어야 한다."""
    src = open(student_view.__file__, encoding="utf-8").read()
    code_lines = [ln for ln in src.splitlines() if not ln.strip().startswith("#")]
    code = "\n".join(code_lines)
    # docstring 경고 문구를 뺀 코드에 grade 키 접근이 없다
    assert '["grade"]' not in code and ".get(\"grade\")" not in code and "'grade'" not in code


def test_wait_hint_html():
    assert "예비번호" in student_view.wait_hint_html()


# ── 원장님 순수 함수 ────────────────────────────────────────────────────────
def _rows_with_mixed():
    rows = [
        {"id": "a1", "student_id": "s01", "seq": 1, "sort_order": 1, "school": "가람고", "name": "홍길동", "cohort": "재학생",
         "university": "가나대", "track": "교과", "department": "국문학과", "status": "", "waitlist_no": "", "final_enroll": "", "grade": 2.48, "updated_at": None},
        {"id": "a2", "student_id": "s01", "seq": 1, "sort_order": 2, "school": "가람고", "name": "홍길동", "cohort": "재학생",
         "university": "다라대", "track": "교과", "department": "경영학과", "status": "pass", "waitlist_no": "", "final_enroll": "enroll", "grade": 2.42, "updated_at": "2026-12-27T13:00:00+09:00"},
        {"id": "a3", "student_id": "s02", "seq": 2, "sort_order": 3, "school": "나래고", "name": "김하늘", "cohort": "재학생",
         "university": "마바대", "track": "종합", "department": "수학과", "status": "wait", "waitlist_no": "11", "final_enroll": "", "grade": None, "updated_at": "2026-12-27T12:00:00+09:00"},
        {"id": "a4", "student_id": "s02", "seq": 2, "sort_order": 4, "school": "나래고", "name": "김하늘", "cohort": "재학생",
         "university": "사아대", "track": "교과", "department": "물리학과", "status": "fail", "waitlist_no": "", "final_enroll": "decline", "grade": 3.1, "updated_at": None},
        {"id": "a5", "student_id": "s03", "seq": 3, "sort_order": 5, "school": "나래고", "name": "박서준", "cohort": "졸업생",
         "university": "아자대", "track": "종합", "department": "컴퓨터학과", "status": "extra", "waitlist_no": "3", "final_enroll": "", "grade": 1.9, "updated_at": "2026-12-27T14:00:00+09:00"},
    ]
    return rows


def test_filter_rows():
    rows = _rows_with_mixed()
    assert len(admin_view.filter_rows(rows)) == 5
    assert [r["id"] for r in admin_view.filter_rows(rows, schools=["가람고"])] == ["a1", "a2"]
    assert [r["id"] for r in admin_view.filter_rows(rows, status_labels=["미입력"])] == ["a1"]
    assert [r["id"] for r in admin_view.filter_rows(rows, status_labels=["합격", "추합"])] == ["a2", "a5"]
    assert [r["id"] for r in admin_view.filter_rows(rows, final_labels=["최종등록"])] == ["a2"]
    assert [r["id"] for r in admin_view.filter_rows(rows, final_labels=["미정"])] == ["a1", "a3", "a5"]
    assert [r["id"] for r in admin_view.filter_rows(rows, query="물리")] == ["a4"]
    assert [r["id"] for r in admin_view.filter_rows(rows, query="김하늘")] == ["a3", "a4"]
    assert [r["id"] for r in admin_view.filter_rows(rows, schools=["나래고"], status_labels=["예비", "불합격"])] == ["a3", "a4"]


def test_sort_rows():
    rows = _rows_with_mixed()
    rev = list(reversed(rows))
    assert [r["id"] for r in admin_view.sort_rows(rev, admin_view.SORT_MODES[0])] == ["a1", "a2", "a3", "a4", "a5"]
    assert [r["id"] for r in admin_view.sort_rows(rev, admin_view.SORT_MODES[1])] == ["a2", "a5", "a3", "a4", "a1"]
    assert [r["id"] for r in admin_view.sort_rows(rows, admin_view.SORT_MODES[2])] == ["a1", "a2", "a3", "a4", "a5"]  # 가람고 → 나래고(김하늘 → 박서준)
    assert [r["id"] for r in admin_view.sort_rows(rows, admin_view.SORT_MODES[3])] == ["a5", "a2", "a3", "a1", "a4"]


def test_student_summary_and_html():
    rows = _rows_with_mixed()
    students = [
        {"id": "s01", "seq": 1, "school": "가람고", "name": "홍길동", "cohort": "재학생", "active": True, "request_memo": ""},
        {"id": "s02", "seq": 2, "school": "나래고", "name": "김하늘", "cohort": "재학생", "active": True, "request_memo": "요청 <script>x</script>"},
        {"id": "s03", "seq": 3, "school": "나래고", "name": "박서준", "cohort": "졸업생", "active": False, "request_memo": ""},
    ]
    summary = admin_view.student_summary_rows(students, rows)
    assert [r["student_id"] for r in summary] == ["s01", "s02", "s03"]
    s1 = summary[0]
    assert s1["total"] == 2 and s1["entered"] == 1 and s1["none"] == 1 and s1["pass"] == 1
    assert s1["enroll"] == 1 and s1["final_none"] == 1 and s1["updated_at"] == "2026-12-27T13:00:00+09:00"
    s2 = summary[1]
    assert s2["wait"] == 1 and s2["fail"] == 1 and s2["decline"] == 1
    html = admin_view.student_summary_html(summary)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "합계 — 학생 3명" in html
    assert ">5<" in html  # 합계 지원 5

    table = admin_view.admin_table_html(rows)
    assert "대학별 등급" in table and "2.48" in table and "1.90" in table
    assert "badge-pass" in table and "badge-wait" in table and "badge-none" in table
    assert "예비번호" in table and ">11<" in table

    links = admin_view.links_table_html(students, {r["student_id"]: r for r in summary})
    assert "중지" in links and "badge-off" in links and "1/2" in links

    cards = admin_view.summary_cards_html(parsing.summarize_applications(rows, students))
    assert "총 학생" in cards and "총 지원" in cards and "미입력" in cards and "최종등록" in cards
    assert ">3<" in cards and ">5<" in cards


def test_admin_login_error():
    lim = auth.LoginLimiter()
    assert "ADMIN_PASSWORD" in admin_view.admin_login_error("", lim)
    assert admin_view.admin_login_error("secret", lim) is None
