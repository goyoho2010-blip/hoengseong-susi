"""테스트 공용 — 전부 **더미 데이터**만 쓴다(실제 학생 이름·학교·토큰·비번 없음)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import parsing  # noqa: E402

HEADER = ["성명", "학교", "대학별 등급", "대학", "전형", "학과", "합격/불합/예비번호", "예비번호", "최종등록"]

# (성명, 학교, 구분, [(등급, 대학, 전형, 학과, 결과, 예비번호칸, 최종등록)])
DUMMY_BLOCKS = [
    (
        "홍길동",
        "가람고",
        "재학생",
        [
            (2.48, "가나대", "학생부종합(농어촌)", "국문학과", "N", None, None),
            (2.42, "다라대", "학생부교과", "경영학과", "합격", None, None),
            (2.48, "마바대", "종합", "역사교육과", "예비11", None, None),
            (2.48, "사아대", "교과", "수학과", "합격 추합", None, None),
            (2.48, "아자대", "종합", "물리학과", None, None, None),
        ],
    ),
    (
        "김하늘",
        "가람고",
        "재학생",
        [
            (3.52, "바차대", "교과", "간호학과", "예비 17", None, None),
            (3.52, "차카대", "종합", "간호학과", "예비그룹b", None, None),
            (3.52, "카타대", "교과", "의예과", "예비2번", None, None),
            (3.3, "타파대", "종합", "약학과", None, None, None),
        ],
    ),
    (
        "이바다",
        "나래고",
        "재학생",
        [
            (2.5, "파하대", "교과", "교육학과", "예비", None, None),
            (2.6, "하가대", "종합", "심리학과", " N", None, None),
        ],
    ),
    (
        "박서준",
        "나래고",
        "재학생",
        [
            (1.9, "가나대", "종합", "컴퓨터공학과", "합격", None, None),
        ],
    ),
    (
        "최유진",
        "나래고",
        "졸업생",
        [
            (None, "가나대", "지역균형", "ICT공과", "합격", None, None),
            (None, "다라대", "지역교과", "의예과", "예비3", None, None),
            (None, "마바대", "지역교과", "약학과", "예비3", None, None),
        ],
    ),
]

# 더미 기대값
EXPECTED_STUDENTS = 5
EXPECTED_APPS = 15
EXPECTED_STATUS = {"": 2, "pass": 3, "extra": 1, "wait": 7, "fail": 2}


def build_dummy_workbook(include_second_sheet: bool = True):
    """원천 엑셀과 같은 모양(병합·반복 머리글·졸업생 구역·빈 행)의 더미 워크북."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(HEADER)
    r = 2
    for name, school, cohort, apps in DUMMY_BLOCKS[:4]:
        start = r
        for i, (grade, univ, track, dept, res, wait, final) in enumerate(apps):
            if i == 0:
                ws.cell(r, 1, name)
                ws.cell(r, 2, school)
            ws.cell(r, 3, grade)
            ws.cell(r, 4, univ)
            ws.cell(r, 5, track)
            ws.cell(r, 6, dept)
            ws.cell(r, 7, res)
            ws.cell(r, 8, wait)
            ws.cell(r, 9, final)
            r += 1
        ws.merge_cells(start_row=start, start_column=1, end_row=r - 1, end_column=1)
        ws.merge_cells(start_row=start, start_column=2, end_row=r - 1, end_column=2)
        if cohort == "재학생" and name != "박서준":
            # 학생 블록 사이에 반복 머리글
            for c, h in enumerate(["성명", "학교", "대학별 등급", "대학", "전형", "학과", None, None, None], start=1):
                ws.cell(r, c, h)
            r += 1
    # 빈 행 + 졸업생 구역
    r += 1
    ws.cell(r, 1, "졸업생")
    r += 1
    name, school, cohort, apps = DUMMY_BLOCKS[4]
    for grade, univ, track, dept, res, wait, final in apps:
        ws.cell(r, 1, name)  # 졸업생 구역은 이름이 매 줄 반복된다
        ws.cell(r, 2, school)
        ws.cell(r, 3, grade)
        ws.cell(r, 4, univ)
        ws.cell(r, 5, track)
        ws.cell(r, 6, dept)
        ws.cell(r, 7, res)
        ws.cell(r, 8, wait)
        ws.cell(r, 9, final)
        r += 1

    if include_second_sheet:
        ws2 = wb.create_sheet("Sheet1 (2)")
        for row in ws.iter_rows(values_only=True):
            ws2.append([row[0], row[1], row[3], row[4], row[5], row[6], row[7], row[8]])
    return wb


def build_dummy_workbook_bytes() -> bytes:
    buf = io.BytesIO()
    build_dummy_workbook().save(buf)
    return buf.getvalue()


@pytest.fixture(scope="session")
def dummy_xlsx_bytes() -> bytes:
    return build_dummy_workbook_bytes()


@pytest.fixture
def parsed_dummy(dummy_xlsx_bytes) -> parsing.ParsedData:
    return parsing.parse_source_workbook(dummy_xlsx_bytes)


@pytest.fixture
def dummy_students_and_apps(parsed_dummy):
    """DB/내보내기 테스트용 — parsed 를 저장소 dict 모양으로."""
    students = [
        {"id": s["id"], "seq": s["seq"], "school": s["school"], "name": s["name"], "cohort": s["cohort"], "token": f"tok{s['seq']:02d}", "active": True, "request_memo": ""}
        for s in parsed_dummy.students
    ]
    apps = []
    for a in parsed_dummy.applications:
        apps.append(
            {
                "id": a["id"],
                "student_id": a["student_id"],
                "sort_order": a["sort_order"],
                "grade": a["grade"],
                "university": a["university"],
                "track": a["track"],
                "department": a["department"],
                "status": a["status"],
                "waitlist_no": a["waitlist_no"],
                "final_enroll": a["final_enroll"],
                "updated_at": "2026-12-27T10:00:00+09:00" if a["sort_order"] % 3 == 0 else None,
                "created_at": "2026-12-27T09:00:00+09:00",
            }
        )
    return students, apps


@pytest.fixture
def seeded_store(tmp_path, parsed_dummy):
    """더미 parsed 로 SQLite 저장소를 채워 돌려준다 → (store, tokens_by_student_id, passwords)."""
    import db

    store = db.Store(data_path=tmp_path / "test.sqlite")
    creds = []
    for s in parsed_dummy.students:
        public, pw = store.create_student(
            seq=s["seq"], school=s["school"], name=s["name"], cohort=s["cohort"], password=auth.generate_password()
        )
        creds.append({"id": public["id"], "token": public["token"], "password": pw})
    rows = []
    for a in parsed_dummy.applications:
        rows.append(
            {
                "id": a["id"],
                "student_id": a["student_id"],
                "sort_order": a["sort_order"],
                "grade": a["grade"],
                "university": a["university"],
                "track": a["track"],
                "department": a["department"],
                "status": a["status"],
                "waitlist_no": a["waitlist_no"],
                "final_enroll": a["final_enroll"],
                "created_at": "2026-12-27T09:00:00+09:00",
            }
        )
    store.upsert_applications(rows)
    return store, creds


def make_full_student_row(student_id: str, seq: int, school: str, name: str, token: str, password: str, cohort: str = "재학생") -> dict:
    salt, h, it = auth.hash_password(password)
    return {
        "id": student_id,
        "seq": seq,
        "school": school,
        "name": name,
        "cohort": cohort,
        "token": token,
        "password_salt": salt,
        "password_hash": h,
        "password_iter": it,
        "active": True,
        "request_memo": "",
        "last_login_at": None,
        "created_at": "2026-12-27T09:00:00+09:00",
        "updated_at": "2026-12-27T09:00:00+09:00",
    }
