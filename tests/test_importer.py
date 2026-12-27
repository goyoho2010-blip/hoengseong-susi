"""엑셀 일괄 업로드(미리보기·반영) 테스트."""

from __future__ import annotations

import copy

import pytest

import auth
import importer
import parsing


def _clone(parsed: parsing.ParsedData) -> parsing.ParsedData:
    return parsing.ParsedData(
        students=copy.deepcopy(parsed.students),
        applications=copy.deepcopy(parsed.applications),
        warnings=list(parsed.warnings),
        sheet_name=parsed.sheet_name,
        has_grade=parsed.has_grade,
    )


def test_plan_same_file_has_no_changes(seeded_store, parsed_dummy):
    store, _ = seeded_store
    students = store.list_students()
    apps = store.list_all_applications()
    for mode in (importer.MODE_OVERWRITE, importer.MODE_FILL):
        plan = importer.build_import_plan(students, apps, parsed_dummy, mode=mode)
        s = importer.plan_summary(plan)
        assert s["new_students"] == 0 and s["matched_students"] == 5
        assert s["app_inserts"] == 0 and s["app_updates"] == 0
        assert s["unchanged"] == 15
        assert s["obsolete_changes"] == 0 and s["fill_changes"] == 0


def test_fill_blank_mode_keeps_student_entries(seeded_store, parsed_dummy):
    store, creds = seeded_store
    # 먼저 학생 1명이 결과를 입력했다고 하자
    store.update_student_application("a001", "s01", "pass", "", "enroll")  # 원본은 fail
    parsed = _clone(parsed_dummy)
    parsed.applications[0]["status"] = "pass"   # 엑셀엔 pass
    parsed.applications[4]["status"] = "wait"   # a005 (원본 빈칸)
    parsed.applications[4]["waitlist_no"] = "5"
    parsed.applications[1]["status"] = ""        # a002 엑셀이 빈칸이어도 기존 pass 유지돼야 함

    result = importer.apply_import(store, parsed, mode=importer.MODE_FILL)
    assert result["applied"] is True and result["mode"] == importer.MODE_FILL
    apps = {a["id"]: a for a in store.list_all_applications()}
    assert apps["a001"]["status"] == "pass" and apps["a001"]["final_enroll"] == "enroll"  # 그대로
    assert apps["a002"]["status"] == "pass"   # 빈칸 엑셀이 지우지 않는다
    assert apps["a005"]["status"] == "wait" and apps["a005"]["waitlist_no"] == "5"  # 빈칸만 채움
    assert result["apps_updated"] == 1 and result["apps_inserted"] == 0


def test_overwrite_mode_updates_nonblank_cells_only(seeded_store, parsed_dummy):
    store, _ = seeded_store
    store.update_student_application("a001", "s01", "pass", "", "enroll")
    parsed = _clone(parsed_dummy)
    parsed.applications[0]["status"] = "fail"    # 엑셀 값(비어 있지 않음)으로 덮어쓴다
    parsed.applications[1]["status"] = ""        # 엑셀 빈칸 → 기존 pass 유지
    parsed.applications[4]["status"] = "wait"
    parsed.applications[4]["waitlist_no"] = "8"
    # 엑셀에 등급이 없는 형식이라 기존 등급은 유지돼야 한다
    for a in parsed.applications:
        a["grade"] = None

    result = importer.apply_import(store, parsed, mode=importer.MODE_OVERWRITE)
    apps = {a["id"]: a for a in store.list_all_applications()}
    assert apps["a001"]["status"] == "fail" and apps["a001"]["final_enroll"] == "enroll"  # 최종등록은 유지
    assert apps["a001"]["grade"] == pytest.approx(2.48)  # 등급도 유지
    assert apps["a002"]["status"] == "pass"  # 빈칸은 지우지 않음
    assert apps["a005"]["status"] == "wait" and apps["a005"]["waitlist_no"] == "8"
    assert result["apps_updated"] == 2
    assert apps["a001"]["updated_at"] is not None


def test_import_adds_new_student_and_applications(seeded_store, parsed_dummy):
    store, _ = seeded_store
    parsed = _clone(parsed_dummy)
    parsed.students.append({"id": "s99", "seq": 99, "school": "다솜고", "name": "신입생", "cohort": "재학생"})
    parsed.applications.append(
        {
            "id": "a999",
            "student_id": "s99",
            "student_seq": 99,
            "school": "다솜고",
            "name": "신입생",
            "cohort": "재학생",
            "sort_order": 999,
            "source_row": 99,
            "grade": 2.0,
            "university": "가나대",
            "track": "교과",
            "department": "철학과",
            "status": "pass",
            "waitlist_no": "",
            "final_enroll": "",
            "raw_status": "합격",
        }
    )
    # 기존 학생에게 새 지원 건
    parsed.applications.append(
        {
            "id": "a998",
            "student_id": "s01",
            "student_seq": 1,
            "school": "가람고",
            "name": "홍길동",
            "cohort": "재학생",
            "sort_order": 998,
            "source_row": 98,
            "grade": 2.3,
            "university": "자차대",
            "track": "종합",
            "department": "심리학과",
            "status": "wait",
            "waitlist_no": "9",
            "final_enroll": "",
            "raw_status": "예비9",
        }
    )
    plan = importer.build_import_plan(store.list_students(), store.list_all_applications(), parsed, mode=importer.MODE_OVERWRITE)
    summary = importer.plan_summary(plan)
    assert summary["new_students"] == 1 and summary["app_inserts"] == 2

    result = importer.apply_import(store, parsed, mode=importer.MODE_OVERWRITE)
    assert result["apps_inserted"] == 2
    created = result["students_created"]
    assert len(created) == 1
    c = created[0]
    assert c["name"] == "신입생" and c["school"] == "다솜고" and c["seq"] == 6
    assert c["student_id"] == "s06"
    assert len(c["token"]) == 16 and auth.is_wellformed_password(c["password"])
    # 새 학생은 새 토큰·비번으로 로그인된다
    row = store.get_student_auth_by_token(c["token"])
    assert row and auth.check_student_credentials(row, "다솜고", "신입생", c["password"])
    # 새 지원 건이 저장됐다
    new_apps = [a for a in store.list_all_applications() if a["university"] == "가나대" and a["department"] == "철학과"]
    assert len(new_apps) == 1 and new_apps[0]["student_id"] == "s06" and new_apps[0]["status"] == "pass"
    added = [a for a in store.list_all_applications() if a["university"] == "자차대"]
    assert len(added) == 1 and added[0]["student_id"] == "s01" and added[0]["waitlist_no"] == "9"
    # 기존 15건은 그대로
    assert len(store.list_all_applications()) == 17
    # 새 지원 건 id 가 기존 id 와 겹치지 않는다
    assert len({a["id"] for a in store.list_all_applications()}) == 17


def test_import_matches_existing_student_and_keeps_credentials(seeded_store, parsed_dummy):
    store, creds = seeded_store
    before = {s["id"]: (s["token"],) for s in store.list_students()}
    parsed = _clone(parsed_dummy)
    parsed.students[0]["school"] = "가람고등학교"  # 표기 차이 관대
    parsed.students[0]["name"] = "홍 길동"
    result = importer.apply_import(store, parsed, mode=importer.MODE_OVERWRITE)
    assert result["students_created"] == []
    after = {s["id"]: (s["token"],) for s in store.list_students()}
    assert after == before
    assert len(store.list_students()) == 5


def test_preview_mode_refuses_to_apply(seeded_store, parsed_dummy):
    store, _ = seeded_store
    with pytest.raises(ValueError):
        importer.apply_import(store, parsed_dummy, mode=importer.MODE_PREVIEW)
