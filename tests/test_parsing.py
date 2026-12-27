"""원천 엑셀 파싱·상태 정규화 테스트(더미 데이터)."""

from __future__ import annotations

import io

import openpyxl
import pytest

import parsing
from conftest import EXPECTED_APPS, EXPECTED_STATUS, EXPECTED_STUDENTS, HEADER


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, ("", "")),
        ("", ("", "")),
        ("   ", ("", "")),
        ("N", ("fail", "")),
        (" n ", ("fail", "")),
        ("불합격", ("fail", "")),
        ("합격", ("pass", "")),
        (" 합격 ", ("pass", "")),
        ("합격 추합", ("extra", "")),
        ("추합", ("extra", "")),
        ("추가합격", ("extra", "")),
        ("예비11", ("wait", "11")),
        ("예비 17", ("wait", "17")),
        ("예비2번", ("wait", "2")),
        ("예비", ("wait", "")),
        ("예비그룹b", ("wait", "예비그룹b")),
        ("예비 그룹A", ("wait", "예비그룹A")),
        ("?", ("", "")),
    ],
)
def test_normalize_status(raw, expected):
    assert parsing.normalize_status(raw) == expected


def test_normalize_status_explicit_waitlist():
    assert parsing.normalize_status(None, "7") == ("wait", "7")
    assert parsing.normalize_status("예비", "12번") == ("wait", "12")
    assert parsing.normalize_status("예비", 5) == ("wait", "5")


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, ""),
        ("", ""),
        ("미정", ""),
        ("최종등록", "enroll"),
        ("등록", "enroll"),
        ("등록포기", "decline"),
        ("포기", "decline"),
        ("O", "enroll"),
    ],
)
def test_normalize_final(raw, expected):
    assert parsing.normalize_final(raw) == expected


def test_clean_waitlist():
    assert parsing.clean_waitlist("  13  ") == "13"
    assert parsing.clean_waitlist("예비 그룹 b") == "예비 그룹 b"
    assert parsing.clean_waitlist("x" * 100) == "x" * parsing.WAITLIST_MAX_LEN
    assert parsing.clean_waitlist(None) == ""


def test_validators():
    assert parsing.is_valid_status("pass") and parsing.is_valid_status("")
    assert not parsing.is_valid_status("합격")
    assert parsing.is_valid_final("enroll") and parsing.is_valid_final("")
    assert not parsing.is_valid_final("최종등록")


def test_parse_dummy_workbook_counts(parsed_dummy):
    assert parsed_dummy.sheet_name == "Sheet1"
    assert parsed_dummy.has_grade is True
    assert len(parsed_dummy.students) == EXPECTED_STUDENTS
    assert len(parsed_dummy.applications) == EXPECTED_APPS
    assert parsed_dummy.warnings == []
    stats = parsed_dummy.stats
    assert stats["by_status"] == EXPECTED_STATUS
    assert stats["entered"] == EXPECTED_APPS - 2
    assert stats["unentered"] == 2
    assert stats["applications"] == EXPECTED_APPS
    assert {b["school"] for b in stats["by_school"]} == {"가람고", "나래고"}


def test_parse_forward_fill_and_graduated_grouping(parsed_dummy):
    by_id = {s["id"]: s for s in parsed_dummy.students}
    # 병합 칸 forward-fill — 모든 지원 건에 학생 정보가 붙어 있다
    for a in parsed_dummy.applications:
        s = by_id[a["student_id"]]
        assert a["name"] == s["name"] and a["school"] == s["school"] and a["cohort"] == s["cohort"]
    grad = [s for s in parsed_dummy.students if s["cohort"] == "졸업생"]
    assert len(grad) == 1 and grad[0]["name"] == "최유진"
    grad_apps = [a for a in parsed_dummy.applications if a["student_id"] == grad[0]["id"]]
    assert len(grad_apps) == 3  # 이름이 매 줄 반복돼도 한 학생으로 묶인다
    assert [s["school"] for s in parsed_dummy.students].count("가람고") == 2


def test_parse_app_fields_and_order(parsed_dummy):
    apps = parsed_dummy.applications
    assert [a["sort_order"] for a in apps] == list(range(1, EXPECTED_APPS + 1))
    assert len({a["id"] for a in apps}) == EXPECTED_APPS
    assert all(a["id"].startswith("a") for a in apps)
    # 예비번호 분리
    waits = {a["waitlist_no"] for a in apps if a["status"] == "wait"}
    assert {"11", "17", "2", "예비그룹b", ""} <= waits
    # 등급(숫자)과 빈 등급
    first = apps[0]
    assert first["university"] == "가나대" and first["grade"] == pytest.approx(2.48)
    assert first["status"] == "fail"
    assert any(a["grade"] is None for a in apps)
    # 반복 머리글 행은 학생으로 세지 않는다
    assert "성명" not in {s["name"] for s in parsed_dummy.students}
    # 헤더/블록 순서: 홍길동은 5건
    assert sum(1 for a in apps if a["name"] == "홍길동") == 5


def test_parse_sheet_without_grade(dummy_xlsx_bytes):
    parsed = parsing.parse_source_workbook(dummy_xlsx_bytes, sheet_name="Sheet1 (2)")
    assert parsed.has_grade is False
    assert len(parsed.applications) == EXPECTED_APPS
    assert all(a["grade"] is None for a in parsed.applications)
    # 기본 선택은 '대학별 등급'이 있는 시트
    auto = parsing.parse_source_workbook(dummy_xlsx_bytes)
    assert auto.sheet_name == "Sheet1" and auto.has_grade


def test_parse_missing_header_raises():
    wb = openpyxl.Workbook()
    wb.active.append(["아무", "엉뚱한", "표"])
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(parsing.ParseError):
        parsing.parse_source_workbook(buf.getvalue())


def test_parse_wait_only_in_waitlist_column_and_unknown_status():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEADER)
    ws.append(["가학생", "다솜고", 2.1, "가나대", "교과", "국문학과", None, 7, None])
    ws.append([None, None, 2.1, "다라대", "교과", "사학과", "이상한값", None, None])
    buf = io.BytesIO()
    wb.save(buf)
    parsed = parsing.parse_source_workbook(buf.getvalue(), sheet_name="Sheet")
    a1, a2 = parsed.applications
    assert (a1["status"], a1["waitlist_no"]) == ("wait", "7")
    assert a2["status"] == ""  # 모르는 값은 미입력으로 두고 경고
    assert any("알아보지 못해" in w for w in parsed.warnings)
    assert len(parsed.students) == 1  # 이름·학교 forward-fill


def test_join_records_and_summarize(parsed_dummy):
    rows = parsing.join_records(parsed_dummy.students, parsed_dummy.applications)
    assert len(rows) == EXPECTED_APPS
    assert [int(r["seq"]) for r in rows] == sorted(int(r["seq"]) for r in rows)
    assert all(r["name"] and r["school"] for r in rows)
    stats = parsing.summarize_applications(rows)
    assert stats["students"] == EXPECTED_STUDENTS
    assert stats["by_status"] == EXPECTED_STATUS
    assert sum(b["applications"] for b in stats["by_school"]) == EXPECTED_APPS
    assert sum(b["students"] for b in stats["by_school"]) == EXPECTED_STUDENTS
    # 학기·최종등록 기본값은 전부 미정
    assert stats["by_final"] == {"": EXPECTED_APPS, "enroll": 0, "decline": 0}


def test_status_sort_order_constant():
    order = parsing.STATUS_SORT_ORDER
    assert order["pass"] < order["extra"] < order["wait"] < order["fail"] < order[""]
