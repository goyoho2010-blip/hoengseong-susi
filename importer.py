"""원천 엑셀 일괄 업로드 — 미리보기 계획(build_import_plan)과 반영(apply_import).

규칙
- 학생은 (정규화한 학교, 정규화한 이름)으로 기존 명부와 맞춘다. 맞으면 기존 id·토큰·비번 유지,
  없으면 새 학생(새 토큰·새 6자리 비번 발급 → 반영 직후 화면에 1회 표시).
- 지원 건은 (학생, 대학, 전형, 학과)로 맞춘다.
- 반영 방식 두 가지:
  · overwrite  : 엑셀에 **값이 적힌 칸만** 덮어쓴다(엑셀 빈칸으로 학생이 입력한 결과를 지우지 않는다).
  · fill_blank : DB가 빈 칸인 곳만 엑셀 값으로 채운다(이미 들어온 학생 입력은 그대로).
- 엑셀에 `대학별 등급`이 없으면(Sheet1 (2) 형식) 기존 등급을 지우지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

import auth
import clock
import parsing
from parsing import (
    FINAL_NONE,
    STATUS_EXTRA,
    STATUS_NONE,
    STATUS_WAIT,
)

MODE_OVERWRITE = "overwrite"
MODE_FILL = "fill_blank"
MODE_PREVIEW = "preview"


def _key_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _person_key(school: Any, name: Any) -> tuple[str, str]:
    return auth.normalize_school(school), auth.normalize_name(name)


def _app_key(student_id: str, university: Any, track: Any, department: Any) -> tuple[str, str, str, str]:
    return student_id, _key_text(university), _key_text(track), _key_text(department)


@dataclass
class ImportPlan:
    mode: str  # 안내용
    new_students: list[dict] = field(default_factory=list)
    matched_students: int = 0
    ambiguous_students: list[dict] = field(default_factory=list)
    app_updates: list[dict] = field(default_factory=list)  # {"existing": row, "parsed": row}
    app_inserts: list[dict] = field(default_factory=list)   # {"row": row}
    warnings: list[str] = field(default_factory=list)
    overwrite_changes: int = 0
    fill_changes: int = 0
    unchanged: int = 0


def _merged_values(existing: Mapping[str, Any], parsed_app: Mapping[str, Any], mode: str) -> dict:
    """기존 지원 건에 엑셀 값을 합쳐 새 값(변경 여부 포함)을 만든다."""
    old = {
        "status": existing.get("status") or STATUS_NONE,
        "waitlist_no": existing.get("waitlist_no") or "",
        "final_enroll": existing.get("final_enroll") or FINAL_NONE,
        "grade": existing.get("grade"),
    }
    new = dict(old)
    p_status = parsed_app.get("status") or STATUS_NONE
    p_wait = parsing.clean_waitlist(parsed_app.get("waitlist_no"))
    p_final = parsed_app.get("final_enroll") or FINAL_NONE
    p_grade = parsed_app.get("grade")

    if mode == MODE_FILL:
        if old["status"] == STATUS_NONE and p_status != STATUS_NONE:
            new["status"] = p_status
            new["waitlist_no"] = p_wait if p_status in (STATUS_WAIT, STATUS_EXTRA) else ""
        elif old["status"] in (STATUS_WAIT, STATUS_EXTRA) and not old["waitlist_no"] and p_wait and p_status == old["status"]:
            new["waitlist_no"] = p_wait
        if old["final_enroll"] == FINAL_NONE and p_final != FINAL_NONE:
            new["final_enroll"] = p_final
        if old["grade"] is None and p_grade is not None:
            new["grade"] = p_grade
    else:  # overwrite — 값이 적힌 칸만
        if p_status != STATUS_NONE:
            new["status"] = p_status
            if p_status in (STATUS_WAIT, STATUS_EXTRA):
                if p_wait:
                    new["waitlist_no"] = p_wait
                elif old["status"] != p_status:
                    new["waitlist_no"] = ""
            else:
                new["waitlist_no"] = ""
        if p_final != FINAL_NONE:
            new["final_enroll"] = p_final
        if p_grade is not None:
            new["grade"] = p_grade

    return {"old": old, "new": new, "changed": new != old}


def build_import_plan(
    existing_students: list[dict],
    existing_applications: list[dict],
    parsed: parsing.ParsedData,
    mode: str = MODE_OVERWRITE,
) -> ImportPlan:
    plan = ImportPlan(mode=mode)
    plan.warnings.extend(parsed.warnings)

    existing_ids = {s["id"] for s in existing_students}
    next_seq = max([int(s.get("seq") or 0) for s in existing_students] + [0]) + 1
    by_person: dict[tuple[str, str], list[dict]] = {}
    for s in existing_students:
        by_person.setdefault(_person_key(s["school"], s["name"]), []).append(s)

    parsed_to_target: dict[str, dict] = {}
    used_new_keys: set[tuple[str, str]] = set()
    for ps in parsed.students:
        key = _person_key(ps["school"], ps["name"])
        matches = by_person.get(key, [])
        if len(matches) == 1:
            target = matches[0]
            parsed_to_target[ps["id"]] = {"student_id": target["id"], "seq": target["seq"], "action": "existing"}
            plan.matched_students += 1
        elif len(matches) > 1:
            parsed_to_target[ps["id"]] = {"student_id": None, "action": "ambiguous"}
            plan.ambiguous_students.append({"name": ps["name"], "school": ps["school"]})
            plan.warnings.append(f"같은 학교·이름 학생이 명부에 여러 명이라 건너뜀: {ps['school']} {ps['name']}")
        else:
            if key in used_new_keys:
                parsed_to_target[ps["id"]] = {"student_id": None, "action": "duplicate"}
                plan.warnings.append(f"엑셀 안에 같은 학생이 두 번 나와 두 번째를 건너뜀: {ps['school']} {ps['name']}")
                continue
            used_new_keys.add(key)
            seq = next_seq
            next_seq += 1
            sid = f"s{seq:02d}" if seq < 100 else f"s{seq:03d}"
            while sid in existing_ids:
                sid += "x"
            existing_ids.add(sid)
            entry = {
                "student_id": sid,
                "seq": seq,
                "school": ps["school"],
                "name": ps["name"],
                "cohort": ps.get("cohort") or parsing.COHORT_CURRENT,
                "action": "new",
            }
            plan.new_students.append(entry)
            parsed_to_target[ps["id"]] = entry

    by_app_key: dict[tuple[str, str, str, str], dict] = {}
    existing_app_ids = {a["id"] for a in existing_applications}
    for a in existing_applications:
        by_app_key.setdefault(_app_key(a["student_id"], a["university"], a["track"], a["department"]), a)
    next_order = max([int(a.get("sort_order") or 0) for a in existing_applications] + [0]) + 1
    now = clock.now_iso()

    for pa in parsed.applications:
        target = parsed_to_target.get(pa["student_id"])
        if not target or not target.get("student_id"):
            plan.warnings.append(f"학생을 확정하지 못해 건너뛴 지원 건: {pa.get('university', '')} {pa.get('department', '')}")
            continue
        sid = target["student_id"]
        key = _app_key(sid, pa["university"], pa["track"], pa["department"])
        ex = by_app_key.get(key)
        if ex is not None:
            merged = _merged_values(ex, pa, mode)
            if merged["changed"]:
                plan.app_updates.append({"existing": ex, "parsed": pa, "merged": merged})
                if merged["new"] != _merged_values(ex, pa, MODE_FILL)["new"]:
                    pass
            else:
                plan.unchanged += 1
            # 두 방식 모두에서 바뀌는지 따로 세어 미리보기에 보여 준다
            ow = _merged_values(ex, pa, MODE_OVERWRITE)
            fl = _merged_values(ex, pa, MODE_FILL)
            if ow["changed"]:
                plan.overwrite_changes += 1
            if fl["changed"]:
                plan.fill_changes += 1
        else:
            order = next_order
            next_order += 1
            aid = f"a{order:03d}" if order < 1000 else f"a{order:04d}"
            while aid in existing_app_ids:
                aid += "x"
            existing_app_ids.add(aid)
            row = {
                "id": aid,
                "student_id": sid,
                "sort_order": order,
                "grade": pa.get("grade"),
                "university": pa.get("university", ""),
                "track": pa.get("track", ""),
                "department": pa.get("department", ""),
                "status": pa.get("status") or STATUS_NONE,
                "waitlist_no": parsing.clean_waitlist(pa.get("waitlist_no")) if pa.get("status") in (STATUS_WAIT, STATUS_EXTRA) else "",
                "final_enroll": pa.get("final_enroll") or FINAL_NONE,
                "updated_at": None,
                "created_at": now,
            }
            plan.app_inserts.append({"row": row})
    return plan


def plan_summary(plan: ImportPlan) -> dict:
    return {
        "new_students": len(plan.new_students),
        "matched_students": plan.matched_students,
        "ambiguous_students": len(plan.ambiguous_students),
        "app_inserts": len(plan.app_inserts),
        "app_updates": len(plan.app_updates),
        "obsolete_changes": plan.overwrite_changes,
        "fill_changes": plan.fill_changes,
        "unchanged": plan.unchanged,
        "warnings": list(plan.warnings),
    }


def apply_import(store, parsed: parsing.ParsedData, mode: str = MODE_OVERWRITE) -> dict:
    """엑셀을 DB에 반영하고 결과 요약(+새 학생 발급 정보)을 돌려준다."""
    if mode == MODE_PREVIEW:
        raise ValueError("미리보기 모드에서는 반영하지 않습니다.")
    students = store.list_students()
    applications = store.list_all_applications()
    plan = build_import_plan(students, applications, parsed, mode=mode)

    # 1) 새 학생 — 새 토큰·새 6자리 비번 발급(원문은 여기서만 돌려준다)
    created: list[dict] = []
    for ns in plan.new_students:
        public, password = store.create_student(
            seq=ns["seq"],
            school=ns["school"],
            name=ns["name"],
            cohort=ns["cohort"],
            student_id=ns["student_id"],
        )
        created.append(
            {
                "student_id": public["id"],
                "seq": public["seq"],
                "school": public["school"],
                "name": public["name"],
                "token": public["token"],
                "password": password,
            }
        )

    # 2) 새 지원 건 — 한 번에 upsert
    inserted = 0
    if plan.app_inserts:
        inserted = store.upsert_applications([a["row"] for a in plan.app_inserts])

    # 3) 기존 지원 건 갱신 — 바뀐 행만 한 번에 upsert
    updated_rows: list[dict] = []
    now = clock.now_iso()
    for up in plan.app_updates:
        merged = _merged_values(up["existing"], up["parsed"], mode)
        if not merged["changed"]:
            continue
        ex = dict(up["existing"])
        ex.update(merged["new"])
        ex["updated_at"] = now
        updated_rows.append(ex)
    updated = store.upsert_applications(updated_rows) if updated_rows else 0

    summary = plan_summary(plan)
    summary.update(
        {
            "applied": True,
            "mode": mode,
            "students_created": created,
            "apps_inserted": inserted,
            "apps_updated": updated,
        }
    )
    return summary
