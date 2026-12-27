"""원천 엑셀 파싱과 결과 상태 정규화.

- 원천 엑셀은 학생 블록마다 `성명·학교`가 병합(또는 빈칸)이고, 중간에 머리글 행이
  반복되며, 맨 아래에 `졸업생` 구역이 따로 있다. 이 모듈은 그 구조를 읽어
  학생(students)과 지원 건(applications)으로 나눈다.
- 결과 문자열은 DB 코드(`pass`/`extra`/`wait`/`fail`/'')와 예비번호로 나눈다.
  · '합격'            → pass
  · '합격 추합'        → extra (추가합격 = 추합)
  · 'N' / '불합격'     → fail
  · '예비11'/'예비 17' → wait + '11'/'17'
  · '예비2번'          → wait + '2'
  · '예비그룹b'        → wait + '예비그룹b'
  · '예비'             → wait + ''  (번호 미기재)
  · 빈칸               → ''        (미입력)

이 파일에는 실제 학생 데이터가 없다(테스트는 모두 더미 데이터).
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

# ── 상태 코드 ────────────────────────────────────────────────────────────
STATUS_NONE = ""       # 미입력
STATUS_PASS = "pass"   # 합격
STATUS_EXTRA = "extra" # 추합(추가합격)
STATUS_WAIT = "wait"   # 예비
STATUS_FAIL = "fail"   # 불합격

STATUS_VALUES: tuple[str, ...] = (STATUS_NONE, STATUS_PASS, STATUS_EXTRA, STATUS_WAIT, STATUS_FAIL)
STATUS_LABELS: dict[str, str] = {
    STATUS_NONE: "미입력",
    STATUS_PASS: "합격",
    STATUS_EXTRA: "추합",
    STATUS_WAIT: "예비",
    STATUS_FAIL: "불합격",
}
LABEL_TO_STATUS: dict[str, str] = {v: k for k, v in STATUS_LABELS.items()}
# 학생 화면 선택 순서: 미입력 / 합격 / 불합격 / 추합 / 예비
STUDENT_STATUS_ORDER: tuple[str, ...] = (STATUS_NONE, STATUS_PASS, STATUS_FAIL, STATUS_EXTRA, STATUS_WAIT)
# 원장님 결과표 정렬 순서: 합격 → 추합 → 예비 → 불합격 → 미입력
STATUS_SORT_ORDER: dict[str, int] = {
    STATUS_PASS: 0,
    STATUS_EXTRA: 1,
    STATUS_WAIT: 2,
    STATUS_FAIL: 3,
    STATUS_NONE: 4,
}

FINAL_NONE = ""          # 미정
FINAL_ENROLL = "enroll"  # 최종등록
FINAL_DECLINE = "decline"  # 등록포기
FINAL_VALUES: tuple[str, ...] = (FINAL_NONE, FINAL_ENROLL, FINAL_DECLINE)
FINAL_LABELS: dict[str, str] = {
    FINAL_NONE: "미정",
    FINAL_ENROLL: "최종등록",
    FINAL_DECLINE: "등록포기",
}
LABEL_TO_FINAL: dict[str, str] = {v: k for k, v in FINAL_LABELS.items()}
FINAL_ORDER: tuple[str, ...] = (FINAL_NONE, FINAL_ENROLL, FINAL_DECLINE)

COHORT_CURRENT = "재학생"
COHORT_GRADUATED = "졸업생"

WAITLIST_MAX_LEN = 20
MEMO_MAX_LEN = 1000

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class ParseError(ValueError):
    """원천 엑셀을 읽을 수 없을 때."""


# ── 상태 정규화 ──────────────────────────────────────────────────────────
def _compact(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "").replace("\u00a0", " "))


def normalize_status(raw: Any, explicit_waitlist: Any = None) -> tuple[str, str]:
    """원천 결과 문자열 → (상태 코드, 예비번호).

    결과 칸이 비어 있어도 예비번호 칸에 값이 있으면 예비로 본다.
    """
    s = _compact(raw)
    explicit = _normalize_waitlist_text(_compact(explicit_waitlist)) if explicit_waitlist not in (None, "") else ""
    if not s:
        return (STATUS_WAIT, explicit) if explicit else (STATUS_NONE, "")
    upper = s.upper()

    if upper in {"N", "X", "F", "FAIL", "불합격", "미합격", "불"}:
        return STATUS_FAIL, ""
    if "추합" in s or "추가합격" in s or "충원합격" in s:
        return STATUS_EXTRA, ""
    if s.startswith("합격") or upper in {"PASS", "O", "Y"}:
        return STATUS_PASS, ""
    if s.startswith("예비"):
        rest = s[2:].strip("():：-·. ")
        wait = _normalize_waitlist_text(rest)
        if not wait and explicit:
            wait = explicit
        return STATUS_WAIT, wait
    return STATUS_NONE, ""


def _normalize_waitlist_text(rest: str) -> str:
    if not rest:
        return ""
    m = re.fullmatch(r"(\d+)(?:번)?", rest)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(\d+)번(?:까지|차)?", rest)
    if m:
        return m.group(1)
    if rest.startswith("예비"):
        rest = rest[2:]
    return ("예비" + rest)[:WAITLIST_MAX_LEN]


def normalize_final(raw: Any) -> str:
    """최종등록 칸 문자열 → 코드('' / 'enroll' / 'decline')."""
    s = _compact(raw)
    if not s:
        return FINAL_NONE
    if "포기" in s:
        return FINAL_DECLINE
    if "등록" in s or s.upper() in {"O", "Y", "✓", "V"}:
        return FINAL_ENROLL
    return FINAL_NONE


def clean_waitlist(value: Any) -> str:
    """사용자가 입력한 예비번호를 다듬는다(문자·숫자 허용, 공백 정리, 길이 제한)."""
    s = re.sub(r"\s+", " ", str(value or "").replace("\u00a0", " ")).strip()
    return s[:WAITLIST_MAX_LEN]


def is_valid_status(code: Any) -> bool:
    return isinstance(code, str) and code in STATUS_VALUES


def is_valid_final(code: Any) -> bool:
    return isinstance(code, str) and code in FINAL_VALUES


# ── 엑셀 파싱 ─────────────────────────────────────────────────────────────
@dataclass
class ParsedData:
    students: list[dict]
    applications: list[dict]
    warnings: list[str] = field(default_factory=list)
    sheet_name: str = ""
    has_grade: bool = False

    @property
    def stats(self) -> dict:
        return summarize_applications(self.applications, self.students)


def _norm_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").replace("\u00a0", " "))


HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("성명", "이름", "학생명"),
    "school": ("학교", "학교명", "고교", "출신고교"),
    "grade": ("대학별등급", "등급", "내신등급", "대학별내신등급"),
    "university": ("대학", "대학교", "대학명"),
    "track": ("전형", "전형명", "모집전형"),
    "department": ("학과", "모집단위", "학과부", "모집학과", "학과명"),
    "status": ("합격/불합/예비번호", "합격/불합/예비", "합격/불합/예비번호", "결과", "합격여부", "전형결과"),
    "waitlist": ("예비번호", "예비번호", "예비순위"),
    "final": ("최종등록", "등록여부", "최종등록여부"),
}
_ALIAS_LOOKUP: dict[str, str] = {
    _norm_header(alias): field_name
    for field_name, aliases in HEADER_ALIASES.items()
    for alias in aliases
}

_SECTION_LABELS = {
    "성명": "",
    "이름": "",
    "졸업생": COHORT_GRADUATED,
    "재학생": COHORT_CURRENT,
    "학생": "",
}


def _find_header(ws, max_scan: int = 8) -> tuple[int, dict[str, int]] | None:
    """머리글 행을 찾아 (행 번호, {필드: 열 인덱스(0-based)})를 돌려준다."""
    for r in range(1, min(ws.max_row, max_scan) + 1):
        cols: dict[str, int] = {}
        for c in range(1, ws.max_column + 1):
            key = _norm_header(ws.cell(r, c).value)
            field_name = _ALIAS_LOOKUP.get(key)
            if field_name and field_name not in cols:
                cols[field_name] = c - 1
        if "name" in cols and "university" in cols:
            return r, cols
    return None


def _cell_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_grade(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _sid(seq: int) -> str:
    return f"s{seq:02d}" if seq < 100 else f"s{seq:03d}"


def _aid(no: int) -> str:
    return f"a{no:03d}" if no < 1000 else f"a{no:04d}"


def _is_repeated_header(row: list[Any]) -> bool:
    """블록 사이에 반복되는 머리글 행인가(원천 표는 G~I열 머리글이 비어 있는 경우가 있다)."""
    texts = [_norm_header(v) for v in row if v not in (None, "")]
    if not texts:
        return False
    return "성명" in texts and any(t in texts for t in ("대학", "학교", "학과", "전형"))


def parse_worksheet(ws) -> ParsedData:
    """워크시트 하나를 ParsedData로 읽는다."""
    found = _find_header(ws)
    if not found:
        raise ParseError("머리글(성명·대학 …)을 찾을 수 없습니다. 수시 현황 엑셀의 Sheet1 형식인지 확인해 주세요.")
    header_row, cols = found
    warnings: list[str] = []

    def get(row_vals: list[Any], field_name: str) -> Any:
        idx = cols.get(field_name)
        if idx is None or idx >= len(row_vals):
            return None
        return row_vals[idx]

    students: list[dict] = []
    applications: list[dict] = []
    current: dict | None = None
    cohort = COHORT_CURRENT
    app_no = 0
    seen_keys: dict[tuple[str, str], int] = {}

    for r in range(header_row + 1, ws.max_row + 1):
        row_vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        if _is_repeated_header(row_vals):
            continue
        raw_name = _cell_str(get(row_vals, "name"))
        raw_school = _cell_str(get(row_vals, "school"))
        raw_univ = _cell_str(get(row_vals, "university"))
        raw_track = _cell_str(get(row_vals, "track"))
        raw_dept = _cell_str(get(row_vals, "department"))
        raw_status = get(row_vals, "status")
        raw_wait = get(row_vals, "waitlist")
        raw_final = get(row_vals, "final")
        raw_grade = get(row_vals, "grade")

        if not any(v not in (None, "") for v in row_vals):
            continue

        # 구역 표시 행(졸업생 등) — 이름 칸에만 값이 있고 지원 정보가 없는 줄
        if raw_name in _SECTION_LABELS and not raw_univ and not raw_school:
            label = _SECTION_LABELS[raw_name]
            if raw_name == "성명" or raw_name == "이름" or raw_name == "학생":
                continue
            cohort = label
            current = None
            continue

        if raw_name:
            if raw_school:
                school = raw_school
            elif current is not None:
                school = current["school"]
            else:
                school = ""
            same_person = (
                current is not None
                and current["name"] == raw_name
                and current["school"] == school
            )
            if same_person:
                pass  # 졸업생 구역처럼 이름이 매 줄 반복되면 같은 학생으로 묶는다
            else:
                if not school:
                    warnings.append(f"{r}행: 학교가 비어 있습니다.")
                key = (school, raw_name)
                if key in seen_keys:
                    warnings.append(f"{r}행: 같은 학교·이름 학생이 두 번 나옵니다.")
                seq = len(students) + 1
                current = {
                    "id": _sid(seq),
                    "seq": seq,
                    "school": school,
                    "name": raw_name,
                    "cohort": cohort,
                }
                students.append(current)
                seen_keys[key] = seq
        elif raw_school and current is not None and not current["school"]:
            current["school"] = raw_school

        if not raw_univ:
            continue
        if current is None:
            warnings.append(f"{r}행: 학생 이름 없이 지원 건이 나와 건너뛰었습니다.")
            continue

        status, waitlist = normalize_status(raw_status, raw_wait)
        if status != STATUS_WAIT and raw_wait not in (None, ""):
            # 결과 칸은 비어 있는데 예비번호 칸에만 값이 있으면 예비로 본다
            explicit = clean_waitlist(raw_wait)
            if explicit:
                status, waitlist = STATUS_WAIT, _normalize_waitlist_text(_compact(explicit))
        if _compact(raw_status) and status == STATUS_NONE:
            warnings.append(f"{r}행: 결과 '{raw_status}'을(를) 알아보지 못해 미입력으로 두었습니다.")

        app_no += 1
        applications.append(
            {
                "id": _aid(app_no),
                "student_id": current["id"],
                "student_seq": current["seq"],
                "school": current["school"],
                "name": current["name"],
                "cohort": current["cohort"],
                "sort_order": app_no,
                "source_row": r,
                "grade": _parse_grade(raw_grade),
                "university": raw_univ,
                "track": raw_track,
                "department": raw_dept,
                "status": status,
                "waitlist_no": waitlist,
                "final_enroll": normalize_final(raw_final),
                "raw_status": "" if raw_status is None else str(raw_status).strip(),
            }
        )

    has_grade = any(a["grade"] is not None for a in applications)
    return ParsedData(
        students=students,
        applications=applications,
        warnings=warnings,
        sheet_name=str(getattr(ws, "title", "")),
        has_grade=has_grade,
    )


def _open_workbook(source: Any):
    import openpyxl

    if hasattr(source, "worksheets") and hasattr(source, "sheetnames"):
        return source
    if isinstance(source, (bytes, bytearray)):
        return openpyxl.load_workbook(io.BytesIO(source), data_only=True)
    if hasattr(source, "read"):
        data = source.read()
        return openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    return openpyxl.load_workbook(str(Path(source)), data_only=True)


def parse_source_workbook(source: Any, sheet_name: str | None = None) -> ParsedData:
    """원천 엑셀(경로·bytes·파일객체·워크북)을 읽는다.

    sheet_name이 없으면 '대학별 등급' 열이 있는 시트를 먼저 고른다(없으면 처음 읽히는 시트).
    """
    wb = _open_workbook(source)
    if sheet_name:
        if sheet_name not in wb.sheetnames:
            raise ParseError(f"시트 '{sheet_name}'을(를) 찾을 수 없습니다.")
        return parse_worksheet(wb[sheet_name])

    fallback = None
    for ws in wb.worksheets:
        try:
            parsed = parse_worksheet(ws)
        except ParseError:
            continue
        if parsed.has_grade:
            return parsed
        if fallback is None:
            fallback = parsed
    if fallback is not None:
        return fallback
    raise ParseError("읽을 수 있는 시트가 없습니다. 수시 현황 엑셀의 Sheet1 형식인지 확인해 주세요.")


# ── 집계·결합 ─────────────────────────────────────────────────────────────
def summarize_applications(
    applications: Iterable[Mapping[str, Any]],
    students: Iterable[Mapping[str, Any]] | None = None,
) -> dict:
    """지원 건 목록을 상태·최종등록·학교별로 집계한다."""
    apps = list(applications)
    student_list = list(students) if students is not None else None
    by_id = {s.get("id"): s for s in (student_list or [])}

    by_status = {code: 0 for code in STATUS_VALUES}
    by_final = {code: 0 for code in FINAL_VALUES}
    by_school: dict[str, dict[str, Any]] = {}
    student_ids: set[str] = set()
    school_student_ids: dict[str, set[str]] = {}

    for a in apps:
        status = a.get("status") if a.get("status") in by_status else STATUS_NONE
        final = a.get("final_enroll") if a.get("final_enroll") in by_final else FINAL_NONE
        by_status[status] += 1
        by_final[final] += 1
        sid = a.get("student_id")
        if sid is not None:
            student_ids.add(str(sid))
        school = a.get("school")
        if not school and sid is not None and sid in by_id:
            school = by_id[sid].get("school", "")
        school = str(school or "미상")
        school_student_ids.setdefault(school, set())
        bucket = by_school.setdefault(
            school,
            {
                "school": school,
                "students": 0,
                "applications": 0,
                **{code: 0 for code in STATUS_VALUES},
                **{f"final_{code or 'none'}": 0 for code in FINAL_VALUES},
            },
        )
        bucket["applications"] += 1
        bucket[status] += 1
        bucket[f"final_{final or 'none'}"] += 1
        if sid is not None:
            school_student_ids[school].add(str(sid))

    if student_list is not None:
        for s in student_list:
            school = str(s.get("school") or "미상")
            bucket = by_school.setdefault(
                school,
                {
                    "school": school,
                    "students": 0,
                    "applications": 0,
                    **{code: 0 for code in STATUS_VALUES},
                    **{f"final_{code or 'none'}": 0 for code in FINAL_VALUES},
                },
            )
            bucket["students"] += 1
        n_students = len(student_list)
    else:
        for school, ids in school_student_ids.items():
            by_school[school]["students"] = len(ids)
        n_students = len(student_ids)

    total = len(apps)
    entered = total - by_status[STATUS_NONE]
    school_order = sorted(by_school.keys())
    return {
        "students": n_students,
        "applications": total,
        "entered": entered,
        "unentered": by_status[STATUS_NONE],
        "entered_pct": round(entered * 100 / total, 1) if total else 0.0,
        "by_status": by_status,
        "by_final": by_final,
        "by_school": [by_school[k] for k in school_order],
    }


def join_records(students: Iterable[Mapping[str, Any]], applications: Iterable[Mapping[str, Any]]) -> list[dict]:
    """지원 건에 학생 정보(연번·학교·이름·구분)를 붙여 원천 순서로 돌려준다."""
    by_id = {s["id"]: dict(s) for s in students}
    out: list[dict] = []
    for a in applications:
        row = dict(a)
        s = by_id.get(a.get("student_id"), {})
        row["seq"] = s.get("seq", 0)
        row["school"] = s.get("school", row.get("school", ""))
        row["name"] = s.get("name", row.get("name", ""))
        row["cohort"] = s.get("cohort", row.get("cohort", COHORT_CURRENT))
        out.append(row)
    out.sort(key=lambda r: (int(r.get("seq") or 0), int(r.get("sort_order") or 0), str(r.get("id") or "")))
    return out
