"""내보내기 — 원장님용 엑셀(.xlsx), 한글(.hwpx), PDF(.pdf), 배포표·개인링크 목록.

- `.xlsx`: openpyxl 로 3개 시트(전체 현황 · 학생별 요약 · 집계)를 만든다.
- `.hwpx`: `assets/hwpx_base.hwpx`(한글과컴퓨터 HWPX 스캐폴드 기본 서식)를 바탕으로
  `Contents/section0.xml` 을 직접 만들어 넣는다 — 서버(Streamlit Cloud)에 별도 한글 도구 없이
  표준 라이브러리(zipfile + XML 문자열)만으로 열리는 HWPX를 만든다.
  ZIP/XML 무결성은 `validate_hwpx()`로 검사한다(테스트와 화면 다운로드 전 점검).
- `.pdf`: reportlab 으로 A4 가로 결과표를 만든다. 한글 폰트는 저장소의 서브셋 폰트
  `assets/NotoSansCJKkr-Regular-subset.ttf`(SIL OFL 1.1)를 먼저 쓰고, 없으면 시스템의
  Noto Sans CJK / 나눔고딕 등을 찾는다 → 어느 서버에서도 한글이 깨지지 않는다.
- 실제 학생 데이터는 여기 없다. 모든 함수는 인자로 받은 데이터로만 만든다.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping
from xml.sax.saxutils import escape as xml_escape

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import clock
import parsing
from parsing import (
    FINAL_DECLINE,
    FINAL_ENROLL,
    FINAL_LABELS,
    FINAL_NONE,
    STATUS_EXTRA,
    STATUS_FAIL,
    STATUS_LABELS,
    STATUS_NONE,
    STATUS_PASS,
    STATUS_SORT_ORDER,
    STATUS_WAIT,
)

DEFAULT_BASE_URL = "https://26-7-susi.streamlit.app"
_BASE_HWPX = Path(__file__).resolve().parent / "assets" / "hwpx_base.hwpx"

# 브랜드 색(9to10·학습NAVI와 같은 계열: 짙은 남색 + 금색)
NAVY = "16213A"
AMBER = "F59E0B"
HEADER_FILL = PatternFill("solid", fgColor=NAVY)
HEADER_FONT = Font(name="맑은 고딕", size=10, bold=True, color="FFFFFF")
BODY_FONT = Font(name="맑은 고딕", size=10, color="1F2937")
BOLD_FONT = Font(name="맑은 고딕", size=10, bold=True, color="111827")
TITLE_FONT = Font(name="맑은 고딕", size=14, bold=True, color=NAVY)
SUB_FONT = Font(name="맑은 고딕", size=9, color="475569")
NOTE_FONT = Font(name="맑은 고딕", size=9, color="64748B")
ALT_FILL = PatternFill("solid", fgColor="F3F6FB")
TOTAL_FILL = PatternFill("solid", fgColor="E9EEF7")
INPUT_FILL = PatternFill("solid", fgColor="FEF3C7")
THIN = Side(style="thin", color="CBD5E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
LEFT_TOP = Alignment(horizontal="left", vertical="top", wrap_text=True)

STATUS_FILLS = {
    STATUS_PASS: PatternFill("solid", fgColor="D1FAE5"),
    STATUS_EXTRA: PatternFill("solid", fgColor="DBEAFE"),
    STATUS_WAIT: PatternFill("solid", fgColor="FEF3C7"),
    STATUS_FAIL: PatternFill("solid", fgColor="F1F5F9"),
    STATUS_NONE: PatternFill("solid", fgColor="FFFFFF"),
}
STATUS_FONTS = {
    STATUS_PASS: Font(name="맑은 고딕", size=10, bold=True, color="065F46"),
    STATUS_EXTRA: Font(name="맑은 고딕", size=10, bold=True, color="1E40AF"),
    STATUS_WAIT: Font(name="맑은 고딕", size=10, bold=True, color="92400E"),
    STATUS_FAIL: Font(name="맑은 고딕", size=10, color="64748B"),
    STATUS_NONE: Font(name="맑은 고딕", size=10, color="94A3B8"),
}


# ════════════════════════════════════════════════════════════════════════
# 공통
# ════════════════════════════════════════════════════════════════════════
def _xlsx_bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _set_widths(ws, widths: Iterable[float]) -> None:
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _header_row(ws, row: int, headers: list[str], *, fill=HEADER_FILL, font=HEADER_FONT, height: float | None = 22) -> None:
    for c, title in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=c, value=title)
        cell.fill = fill
        cell.font = font
        cell.alignment = CENTER
        cell.border = BORDER
    if height:
        ws.row_dimensions[row].height = height


def _status_label(code: Any) -> str:
    return STATUS_LABELS.get(code if code in STATUS_LABELS else STATUS_NONE, "미입력")


def _final_label(code: Any) -> str:
    return FINAL_LABELS.get(code if code in FINAL_LABELS else FINAL_NONE, "미정")


def _student_rows(students: list[dict], applications: list[dict]) -> list[dict]:
    rows = parsing.join_records(students, applications)
    for r in rows:
        r["updated_at"] = r.get("updated_at") or ""
    return rows


# ════════════════════════════════════════════════════════════════════════
# 1) 원장님용 결과 엑셀 (.xlsx)
# ════════════════════════════════════════════════════════════════════════
RESULT_HEADERS = [
    "성명",
    "학교",
    "대학별 등급",
    "대학",
    "전형",
    "학과",
    "합격/불합/예비번호",
    "예비번호",
    "최종등록",
    "수정시각",
]


def build_results_xlsx(
    students: list[dict],
    applications: list[dict],
    *,
    generated_at: str | None = None,
    cohort_filter: str | None = None,
) -> bytes:
    """원장님용 전체 결과표(.xlsx) — 시트 3장(전체 현황 · 학생별 요약 · 집계)."""
    stamp = generated_at or clock.now_iso()
    rows = _student_rows(students, applications)
    if cohort_filter:
        rows = [r for r in rows if r.get("cohort") == cohort_filter]
        keep_ids = {r["student_id"] for r in rows}
        students = [s for s in students if s["id"] in keep_ids]
    stats = parsing.summarize_applications(rows, students)
    wb = openpyxl.Workbook()

    # ── 시트 1: 전체 현황 (원천 형식 + 최종등록 + 수정시각) ─────────────
    ws = wb.active
    ws.title = "전체 현황"
    _header_row(ws, 1, RESULT_HEADERS)
    for i, r in enumerate(rows, start=2):
        status = r.get("status") if r.get("status") in STATUS_LABELS else STATUS_NONE
        grade = r.get("grade")
        values = [
            r.get("name", ""),
            r.get("school", ""),
            float(grade) if grade not in (None, "") else None,
            r.get("university", ""),
            r.get("track", ""),
            r.get("department", ""),
            _status_label(status),
            r.get("waitlist_no") or "",
            _final_label(r.get("final_enroll")),
            clock.fmt_full(r.get("updated_at")) or "",
        ]
        for c, value in enumerate(values, start=1):
            cell = ws.cell(row=i, column=c, value=value)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = CENTER if c in (2, 3, 7, 8, 9, 10) else LEFT
            if int(r.get("seq") or 0) % 2 == 0:
                cell.fill = ALT_FILL
        # 결과·최종등록 색 구분
        ws.cell(row=i, column=7).fill = STATUS_FILLS.get(status, STATUS_FILLS[STATUS_NONE])
        ws.cell(row=i, column=7).font = STATUS_FONTS.get(status, STATUS_FONTS[STATUS_NONE])
        if r.get("waitlist_no"):
            ws.cell(row=i, column=8).font = BOLD_FONT
        if grade not in (None, ""):
            ws.cell(row=i, column=3).number_format = "0.00"
    last_row = max(1, len(rows) + 1)
    if rows:
        dv_status = DataValidation(
            type="list",
            formula1='"미입력,합격,추합,예비,불합격"',
            allow_blank=True,
            showDropDown=False,
        )
        dv_status.error = "보기 목록의 값(미입력·합격·추합·예비·불합격) 중에서 고르세요."
        dv_status.errorTitle = "결과 값"
        ws.add_data_validation(dv_status)
        dv_status.add(f"G2:G{last_row}")
        dv_final = DataValidation(
            type="list",
            formula1='"미정,최종등록,등록포기"',
            allow_blank=True,
            showDropDown=False,
        )
        ws.add_data_validation(dv_final)
        dv_final.add(f"I2:I{last_row}")
    ws.auto_filter.ref = f"A1:J{last_row}"
    ws.freeze_panes = "A2"
    _set_widths(ws, [10, 11, 9, 15, 30, 17, 15, 9, 11, 17])

    # ── 시트 2: 학생별 요약 ─────────────────────────────────────────────
    ws2 = wb.create_sheet("학생별 요약")
    summary_headers = [
        "연번",
        "학교",
        "성명",
        "구분",
        "지원",
        "입력완료",
        "미입력",
        "합격",
        "추합",
        "예비",
        "불합격",
        "최종등록",
        "등록포기",
        "미정",
        "최근수정",
        "요청메모",
    ]
    _header_row(ws2, 1, summary_headers)
    per_student: dict[str, dict] = {}
    for r in rows:
        sid = r["student_id"]
        b = per_student.setdefault(
            sid,
            {
                "total": 0,
                "pass": 0,
                "extra": 0,
                "wait": 0,
                "fail": 0,
                "none": 0,
                "enroll": 0,
                "decline": 0,
                "final_none": 0,
                "latest": "",
            },
        )
        b["total"] += 1
        st = r.get("status") if r.get("status") in STATUS_LABELS else STATUS_NONE
        b[{STATUS_PASS: "pass", STATUS_EXTRA: "extra", STATUS_WAIT: "wait", STATUS_FAIL: "fail", STATUS_NONE: "none"}[st]] += 1
        fn = r.get("final_enroll") if r.get("final_enroll") in FINAL_LABELS else FINAL_NONE
        b[{FINAL_ENROLL: "enroll", FINAL_DECLINE: "decline", FINAL_NONE: "final_none"}[fn]] += 1
        ts = clock.parse_ts(r.get("updated_at"))
        if ts and (not b["latest"] or ts > clock.parse_ts(b["latest"])):
            b["latest"] = r.get("updated_at") or ""
            b["latest_dt"] = ts
    by_id = {s["id"]: s for s in students}
    ordered_students = sorted(students, key=lambda s: int(s.get("seq") or 0))
    r_idx = 2
    for s in ordered_students:
        b = per_student.get(s["id"], {})
        total = b.get("total", 0)
        entered = total - b.get("none", 0)
        values = [
            int(s.get("seq") or 0),
            s.get("school", ""),
            s.get("name", ""),
            s.get("cohort") or parsing.COHORT_CURRENT,
            total,
            entered,
            b.get("none", 0),
            b.get("pass", 0),
            b.get("extra", 0),
            b.get("wait", 0),
            b.get("fail", 0),
            b.get("enroll", 0),
            b.get("decline", 0),
            b.get("final_none", 0),
            clock.fmt_full(b.get("latest")) or "",
            s.get("request_memo") or "",
        ]
        for c, value in enumerate(values, start=1):
            cell = ws2.cell(row=r_idx, column=c, value=value)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = LEFT if c == 16 else CENTER
        if total - entered > 0:
            ws2.cell(row=r_idx, column=7).font = Font(name="맑은 고딕", size=10, bold=True, color="B45309")
        r_idx += 1
    # 합계 행
    if ordered_students:
        totals = ["", "", "합계", "", stats["applications"], stats["entered"], stats["unentered"],
                  stats["by_status"][STATUS_PASS], stats["by_status"][STATUS_EXTRA], stats["by_status"][STATUS_WAIT],
                  stats["by_status"][STATUS_FAIL], stats["by_final"][FINAL_ENROLL], stats["by_final"][FINAL_DECLINE],
                  stats["by_final"][FINAL_NONE], "", ""]
        for c, value in enumerate(totals, start=1):
            cell = ws2.cell(row=r_idx, column=c, value=value)
            cell.font = BOLD_FONT
            cell.fill = TOTAL_FILL
            cell.border = BORDER
            cell.alignment = CENTER
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:P{max(1, r_idx - 1 if ordered_students else 1)}"
    _set_widths(ws2, [6, 11, 10, 7, 6, 8, 7, 6, 6, 6, 7, 8, 8, 6, 16, 30])

    # ── 시트 3: 집계 ────────────────────────────────────────────────────
    ws3 = wb.create_sheet("집계")
    ws3["A1"] = "2027학년도 횡성인재육성관 수시 결과 집계"
    ws3["A1"].font = TITLE_FONT
    ws3["A2"] = (
        f"기준 {clock.fmt_full(stamp)} (한국 시각) · 학생 {stats['students']}명 · 지원 {stats['applications']}건 · "
        f"입력 {stats['entered']}건({stats['entered_pct']}%) · 미입력 {stats['unentered']}건 · "
        f"합격 {stats['by_status'][STATUS_PASS]} · 추합 {stats['by_status'][STATUS_EXTRA]} · 예비 {stats['by_status'][STATUS_WAIT]} · "
        f"불합격 {stats['by_status'][STATUS_FAIL]} · 최종등록 {stats['by_final'][FINAL_ENROLL]}"
    )
    ws3["A2"].font = SUB_FONT
    ws3["A3"] = "※ 수치 정본은 Supabase 데이터이며, 이 파일은 내보낸 시점 기준입니다."
    ws3["A3"].font = NOTE_FONT

    table_row = 5
    ws3.cell(row=table_row, column=1, value="1) 학교별 · 결과별 건수").font = BOLD_FONT
    table_row += 1
    _header_row(ws3, table_row, ["학교", "합격", "추합", "예비", "불합격", "미입력", "합계"])
    start_data = table_row + 1
    for i, b in enumerate(stats["by_school"]):
        rr = start_data + i
        vals = [b["school"], b[STATUS_PASS], b[STATUS_EXTRA], b[STATUS_WAIT], b[STATUS_FAIL], b[STATUS_NONE], b["applications"]]
        for c, v in enumerate(vals, start=1):
            cell = ws3.cell(row=rr, column=c, value=v)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = LEFT if c == 1 else CENTER
    rr = start_data + len(stats["by_school"])
    totals = ["합계", stats["by_status"][STATUS_PASS], stats["by_status"][STATUS_EXTRA], stats["by_status"][STATUS_WAIT],
              stats["by_status"][STATUS_FAIL], stats["by_status"][STATUS_NONE], stats["applications"]]
    for c, v in enumerate(totals, start=1):
        cell = ws3.cell(row=rr, column=c, value=v)
        cell.font = BOLD_FONT
        cell.fill = TOTAL_FILL
        cell.border = BORDER
        cell.alignment = LEFT if c == 1 else CENTER
    rr += 2

    ws3.cell(row=rr, column=1, value="2) 학교별 · 최종등록 현황").font = BOLD_FONT
    rr += 1
    _header_row(ws3, rr, ["학교", "최종등록", "등록포기", "미정", "합계"])
    rr += 1
    for b in stats["by_school"]:
        vals = [b["school"], b["final_enroll"], b["final_decline"], b["final_none"], b["applications"]]
        for c, v in enumerate(vals, start=1):
            cell = ws3.cell(row=rr, column=c, value=v)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = LEFT if c == 1 else CENTER
        rr += 1
    vals = ["합계", stats["by_final"][FINAL_ENROLL], stats["by_final"][FINAL_DECLINE], stats["by_final"][FINAL_NONE], stats["applications"]]
    for c, v in enumerate(vals, start=1):
        cell = ws3.cell(row=rr, column=c, value=v)
        cell.font = BOLD_FONT
        cell.fill = TOTAL_FILL
        cell.border = BORDER
        cell.alignment = LEFT if c == 1 else CENTER
    rr += 2

    ws3.cell(row=rr, column=1, value="3) 학교별 · 입력 현황").font = BOLD_FONT
    rr += 1
    _header_row(ws3, rr, ["학교", "학생수", "지원건수", "입력완료", "미입력", "입력률(%)"])
    rr += 1
    for b in stats["by_school"]:
        entered = b["applications"] - b[STATUS_NONE]
        pct = round(entered * 100 / b["applications"], 1) if b["applications"] else 0.0
        vals = [b["school"], b["students"], b["applications"], entered, b[STATUS_NONE], pct]
        for c, v in enumerate(vals, start=1):
            cell = ws3.cell(row=rr, column=c, value=v)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = LEFT if c == 1 else CENTER
        rr += 1
    vals = ["합계", stats["students"], stats["applications"], stats["entered"], stats["unentered"], stats["entered_pct"]]
    for c, v in enumerate(vals, start=1):
        cell = ws3.cell(row=rr, column=c, value=v)
        cell.font = BOLD_FONT
        cell.fill = TOTAL_FILL
        cell.border = BORDER
        cell.alignment = LEFT if c == 1 else CENTER
    _set_widths(ws3, [16, 12, 12, 12, 12, 12, 12])

    wb.properties.title = "2027학년도 횡성인재육성관 수시 결과"
    wb.properties.creator = "횡성인재육성관 수시 결과 입력 앱"
    return _xlsx_bytes(wb)


# ════════════════════════════════════════════════════════════════════════
# 2) 한글(.hwpx) 최종 결과표
# ════════════════════════════════════════════════════════════════════════
HWPX_COLS = ["연번", "성명", "학교", "대학별 등급", "대학", "전형", "학과", "결과", "예비번호", "최종등록", "수정시각"]
# A4 가로(84188) 좌우 여백 8504×2 → 본문 폭 67180 HWPUNIT
HWPX_COL_WIDTHS = [3600, 5000, 5000, 4200, 7600, 12600, 8600, 4300, 5000, 4500, 6780]
HWPX_ALIGNS = ["center", "center", "center", "center", "left", "left", "left", "center", "center", "center", "center"]
HWPX_ROW_H = 1150
assert sum(HWPX_COL_WIDTHS) == 67180, sum(HWPX_COL_WIDTHS)


def _hwpx_text(value: Any) -> str:
    s = "" if value is None else str(value)
    s = s.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return xml_escape(s, {'"': "&quot;"})


def _hwpx_augmented_header(header_xml: str) -> str:
    """표 안 9pt 글자용 charPr id 3(보통) · 4(굵게)를 header.xml에 더한다."""
    if '<hh:charPr id="3"' in header_xml and '<hh:charPr id="4"' in header_xml:
        return header_xml
    m0 = re.search(r'<hh:charPr id="0".*?</hh:charPr>', header_xml, flags=re.S)
    m1 = re.search(r'<hh:charPr id="1".*?</hh:charPr>', header_xml, flags=re.S)
    if not m0 or not m1:
        return header_xml
    c3 = m0.group(0).replace('id="0"', 'id="3"', 1).replace('height="1000"', 'height="900"', 1)
    c4 = m1.group(0).replace('id="1"', 'id="4"', 1).replace('height="1800"', 'height="900"', 1)
    if "<hh:charProperties itemCnt=\"3\">" in header_xml:
        header_xml = header_xml.replace("<hh:charProperties itemCnt=\"3\">", "<hh:charProperties itemCnt=\"5\">", 1)
    return header_xml.replace("</hh:charProperties>", c3 + c4 + "</hh:charProperties>", 1)


class _SectionBuilder:
    def __init__(self) -> None:
        self._pid = 0
        self._tid = 0

    def next_pid(self) -> int:
        pid = self._pid
        self._pid += 1
        return pid

    def next_tid(self) -> int:
        self._tid += 1
        return self._tid

    def paragraph(self, text: str, *, para_pr: int = 0, char_pr: int = 0, sec_pr: str = "", sec_ctrl: str = "", horzsize: int = 67180) -> str:
        pid = self.next_pid()
        runs: list[str] = []
        if sec_pr:
            runs.append(f'<hp:run charPrIDRef="{char_pr}">{sec_pr}{sec_ctrl}</hp:run>')
        if text:
            runs.append(f'<hp:run charPrIDRef="{char_pr}"><hp:t>{_hwpx_text(text)}</hp:t></hp:run>')
        if not runs:
            runs.append(f'<hp:run charPrIDRef="{char_pr}"/>')
        lineseg = self._lineseg(horzsize=horzsize)
        return (
            f'<hp:p id="{pid}" paraPrIDRef="{para_pr}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            + "".join(runs)
            + lineseg
            + "</hp:p>"
        )

    @staticmethod
    def _lineseg(horzsize: int, *, vertsize: int = 900, spacing: int = 540) -> str:
        baseline = int(vertsize * 0.85)
        return (
            '<hp:linesegarray><hp:lineseg textpos="0" vertpos="0" '
            f'vertsize="{vertsize}" textheight="{vertsize}" baseline="{baseline}" spacing="{spacing}" '
            f'horzpos="0" horzsize="{horzsize}" flags="393216"/></hp:linesegarray>'
        )

    def table(self, rows: list[list[str]], *, col_widths: list[int], aligns: list[str], header_rows: int = 1, row_h: int = HWPX_ROW_H) -> str:
        n_rows = len(rows)
        n_cols = len(col_widths)
        width = sum(col_widths)
        height = row_h * max(1, n_rows)
        tid = self.next_tid()
        parts: list[str] = [
            f'<hp:tbl id="{tid}" zOrder="0" numberingType="NONE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" '
            f'lock="0" dropcapstyle="None" pageBreak="CELL" repeatHeader="1" rowCnt="{n_rows}" colCnt="{n_cols}" '
            'cellSpacing="0" borderFillIDRef="2" noAdjust="0">',
            f'<hp:sz width="{width}" widthRelTo="ABSOLUTE" height="{height}" heightRelTo="ABSOLUTE" protect="0"/>',
            '<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="0" allowOverlap="0" holdAnchorAndSO="0" '
            'vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>',
            '<hp:outMargin left="283" right="283" top="283" bottom="283"/>',
            '<hp:inMargin left="283" right="283" top="80" bottom="80"/>',
        ]
        cell_mar_lr = 283
        for r_idx, row in enumerate(rows):
            is_header = r_idx < header_rows
            parts.append("<hp:tr>")
            for c_idx in range(n_cols):
                text = row[c_idx] if c_idx < len(row) else ""
                align = aligns[c_idx] if c_idx < len(aligns) else "center"
                para_pr = 9 if align == "center" else 10
                char_pr = 4 if is_header else 3
                pid = self.next_pid()
                cell_w = col_widths[c_idx]
                text_run = f'<hp:run charPrIDRef="{char_pr}"><hp:t>{_hwpx_text(text)}</hp:t></hp:run>' if text else ""
                lineseg = self._lineseg(max(1, cell_w - 2 * cell_mar_lr))
                parts.append(
                    f'<hp:tc name="" header="{1 if is_header else 0}" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="2">'
                    '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" '
                    'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
                    f'<hp:p id="{pid}" paraPrIDRef="{para_pr}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
                    + (text_run if text_run else f'<hp:run charPrIDRef="{char_pr}"/>')
                    + lineseg
                    + "</hp:p></hp:subList>"
                    f'<hp:cellAddr colAddr="{c_idx}" rowAddr="{r_idx}"/>'
                    '<hp:cellSpan colSpan="1" rowSpan="1"/>'
                    f'<hp:cellSz width="{cell_w}" height="{row_h}"/>'
                    f'<hp:cellMargin left="{cell_mar_lr}" right="{cell_mar_lr}" top="80" bottom="80"/>'
                    "</hp:tc>"
                )
            parts.append("</hp:tr>")
        parts.append("</hp:tbl>")
        return "".join(parts)

    def table_paragraph(self, table_xml: str) -> str:
        """표를 담는 문단(한글 표는 문단 안 run 의 컨트롤로 들어간다)."""
        pid = self.next_pid()
        return (
            f'<hp:p id="{pid}" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            f'<hp:run charPrIDRef="0">{table_xml}</hp:run>'
            + self._lineseg(0)
            + "</hp:p>"
        )


def _base_parts() -> tuple[str, list[tuple[zipfile.ZipInfo, bytes]]]:
    """기본 HWPX 템플릿의 (루트 여는 태그, [(ZipInfo, data)])."""
    with zipfile.ZipFile(_BASE_HWPX, "r") as z:
        items = [(info, z.read(info.filename)) for info in z.infolist()]
    base_section = dict((info.filename, data) for info, data in items).get("Contents/section0.xml", b"").decode("utf-8")
    m = re.match(r'(<\?xml[^>]*\?>\s*<hs:sec\b[^>]*>)', base_section)
    if not m:
        raise ValueError("HWPX 기본 서식(section0.xml)을 읽을 수 없습니다.")
    root_open = m.group(1)
    return root_open, items


def _sec_pr_from_base(base_section: str) -> tuple[str, str]:
    """기본 서식의 secPr(용지·여백)과 colPr(단)을 그대로 가져와 여백만 살짝 줄인다."""
    m = re.search(r"<hp:secPr\b.*?</hp:secPr>", base_section, flags=re.S)
    c = re.search(r"<hp:ctrl>\s*<hp:colPr\b[^>]*/>\s*</hp:ctrl>", base_section, flags=re.S)
    sec_pr = m.group(0) if m else ""
    sec_pr = sec_pr.replace('top="5669" bottom="4252"', 'top="3969" bottom="3402"')
    ctrl = c.group(0) if c else '<hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/></hp:ctrl>'
    return sec_pr, ctrl


def build_results_hwpx(
    students: list[dict],
    applications: list[dict],
    *,
    generated_at: str | None = None,
) -> bytes:
    """한글에서 바로 열리는 최종 결과표(.hwpx) — A4 가로, 머리행 반복, 학생별 결과 전체."""
    stamp = generated_at or clock.now_iso()
    rows = _student_rows(students, applications)
    stats = parsing.summarize_applications(rows, students)

    root_open, items = _base_parts()
    part_map = {info.filename: data for info, data in items}
    base_section = part_map["Contents/section0.xml"].decode("utf-8")
    sec_pr, sec_ctrl = _sec_pr_from_base(base_section)

    b = _SectionBuilder()
    blocks: list[str] = []
    # 첫 문단: 용지·단 설정 + 제목
    blocks.append(b.paragraph("2027학년도 횡성인재육성관 수시 결과 현황", para_pr=1, char_pr=1, sec_pr=sec_pr, sec_ctrl=sec_ctrl))
    blocks.append(
        b.paragraph(
            f"기준 {clock.fmt_full(stamp)} (한국 시각) · 학생 {stats['students']}명 · 지원 {stats['applications']}건 · "
            f"합격 {stats['by_status'][STATUS_PASS]} · 추합 {stats['by_status'][STATUS_EXTRA]} · 예비 {stats['by_status'][STATUS_WAIT]} · "
            f"불합격 {stats['by_status'][STATUS_FAIL]} · 미입력 {stats['by_status'][STATUS_NONE]} · "
            f"최종등록 {stats['by_final'][FINAL_ENROLL]} · 등록포기 {stats['by_final'][FINAL_DECLINE]}",
            para_pr=1,
            char_pr=0,
        )
    )
    blocks.append(b.paragraph("1. 학생별 수시 결과 (원천 순서)", para_pr=10, char_pr=2))

    table_rows: list[list[str]] = [list(HWPX_COLS)]
    for r in rows:
        status = r.get("status") if r.get("status") in STATUS_LABELS else STATUS_NONE
        grade = r.get("grade")
        table_rows.append(
            [
                str(int(r.get("seq") or 0)),
                str(r.get("name") or ""),
                str(r.get("school") or ""),
                "" if grade in (None, "") else f"{float(grade):.2f}",
                str(r.get("university") or ""),
                str(r.get("track") or ""),
                str(r.get("department") or ""),
                _status_label(status),
                str(r.get("waitlist_no") or ""),
                _final_label(r.get("final_enroll")),
                clock.fmt_short(r.get("updated_at")) or "",
            ]
        )
    blocks.append(b.table_paragraph(b.table(table_rows, col_widths=HWPX_COL_WIDTHS, aligns=HWPX_ALIGNS)))
    blocks.append(b.paragraph("", para_pr=0, char_pr=0))

    blocks.append(
        b.paragraph(
            "※ 결과 표기: 합격 / 추합(추가 합격·충원 합격) / 예비(예비번호는 오른쪽 칸) / 불합격 / 미입력. "
            "최종등록: 최종등록 / 등록포기 / 미정.",
            para_pr=10,
            char_pr=0,
        )
    )
    blocks.append(
        b.paragraph(
            "※ 수정시각은 학생 또는 원장님이 마지막으로 저장한 시각(한국 시각)입니다. "
            "‘대학별 등급’은 원장님용 자료이며 학생 개인 화면에는 표시되지 않습니다.",
            para_pr=10,
            char_pr=0,
        )
    )
    blocks.append(
        b.paragraph(
            "※ 수치는 내보낸 시점의 Supabase 데이터 기준입니다. 결과가 바뀌면 다시 내려받아 주세요.",
            para_pr=10,
            char_pr=0,
        )
    )
    section_xml = root_open + "".join(blocks) + "</hs:sec>"

    header_xml = _hwpx_augmented_header(part_map["Contents/header.xml"].decode("utf-8"))
    preview_lines = [
        "2027학년도 횡성인재육성관 수시 결과 현황",
        f"학생 {stats['students']}명 · 지원 {stats['applications']}건 · 합격 {stats['by_status'][STATUS_PASS]} · "
        f"추합 {stats['by_status'][STATUS_EXTRA]} · 예비 {stats['by_status'][STATUS_WAIT]} · 불합격 {stats['by_status'][STATUS_FAIL]} · "
        f"미입력 {stats['by_status'][STATUS_NONE]}",
    ]
    preview_bytes = ("\r\n".join(preview_lines) + "\r\n").encode("utf-8")

    replacements = {
        "Contents/header.xml": header_xml.encode("utf-8"),
        "Contents/section0.xml": section_xml.encode("utf-8"),
        "Preview/PrvText.txt": preview_bytes,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zout:
        # mimetype 은 반드시 첫 항목 + 무압축(ZIP_STORED)
        first = items[0][0]
        assert first.filename == "mimetype"
        mime_info = zipfile.ZipInfo("mimetype", date_time=first.date_time)
        mime_info.compress_type = zipfile.ZIP_STORED
        mime_info.external_attr = first.external_attr
        zout.writestr(mime_info, part_map["mimetype"])
        for info, data in items[1:]:
            if info.filename in replacements:
                data = replacements[info.filename]
            new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new_info.compress_type = zipfile.ZIP_DEFLATED
            new_info.external_attr = info.external_attr
            zout.writestr(new_info, data)
    return buf.getvalue()


def validate_hwpx(data: bytes) -> dict:
    """HWPX 무결성 점검 — ZIP 시험, mimetype 첫 항목·무압축, 필수 항목, XML 파싱, 표/행 수."""
    import xml.etree.ElementTree as ET

    out: dict[str, Any] = {"ok": False, "errors": []}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        bad = z.testzip()
        if bad is not None:
            out["errors"].append(f"ZIP 손상 항목: {bad}")
        infos = z.infolist()
        names = [i.filename for i in infos]
        if not names or names[0] != "mimetype":
            out["errors"].append("mimetype 이 첫 항목이 아닙니다.")
        else:
            if infos[0].compress_type != zipfile.ZIP_STORED:
                out["errors"].append("mimetype 이 무압축(ZIP_STORED)이 아닙니다.")
            if z.read("mimetype") != b"application/hwp+zip":
                out["errors"].append("mimetype 내용이 application/hwp+zip 이 아닙니다.")
        required = [
            "version.xml",
            "Contents/header.xml",
            "Contents/section0.xml",
            "Contents/content.hpf",
            "META-INF/container.xml",
            "META-INF/manifest.xml",
        ]
        for req in required:
            if req not in names:
                out["errors"].append(f"필수 항목 누락: {req}")
        parsed_counts = {}
        for name in names:
            if name.endswith((".xml", ".hpf", ".rdf")):
                try:
                    ET.fromstring(z.read(name))
                except ET.ParseError as exc:
                    out["errors"].append(f"XML 파싱 실패({name}): {exc}")
        sec = z.read("Contents/section0.xml").decode("utf-8")
        if "<hs:sec" not in sec or "</hs:sec>" not in sec:
            out["errors"].append("section0.xml 루트가 올바르지 않습니다.")
        parsed_counts["tables"] = sec.count("<hp:tbl ")
        parsed_counts["rows"] = sec.count("<hp:tr>")
        parsed_counts["cells"] = sec.count("<hp:tc ")
        parsed_counts["paragraphs"] = sec.count("<hp:p ")
        out.update(parsed_counts)
        out["entries"] = len(names)
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"HWPX 열기 실패: {exc}")
    out["ok"] = not out["errors"]
    return out


# ════════════════════════════════════════════════════════════════════════
# 3) 배포표 · 개인링크 목록 (.xlsx)
# ════════════════════════════════════════════════════════════════════════
def _base_url_formula(base_cell: str) -> str:
    return f'IF(RIGHT({base_cell},1)="/",LEFT({base_cell},LEN({base_cell})-1),{base_cell})'


def kakao_message(row: Mapping[str, Any], base_url: str = DEFAULT_BASE_URL) -> str:
    """학생에게 보낼 카톡 문구(공통 주소 로그인 · 엑셀 수식과 같은 내용)."""
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    return (
        "[횡성인재육성관 2027학년도 수시 결과 입력 안내]\n"
        f"{row.get('name','')} 학생, 아래 주소로 들어가 학교·이름·비밀번호(4자리)를 입력하면 "
        "본인의 대학지원현황표가 열립니다.\n"
        "지원한 대학별로 결과(합격·추합·예비·불합격)와 예비번호, 최종등록을 골라 저장해 주세요.\n"
        f"▶ 주소: {base}\n"
        f"▶ 본인 확인: 학교 {row.get('school','')} / 이름 {row.get('name','')} / 비밀번호 {row.get('password','')}\n"
        "※ 결과가 바뀌면 같은 주소로 다시 들어가 고칠 수 있습니다. 비밀번호는 본인만 사용해 주세요."
    )


DIST_HEADERS = ["연번", "학교", "이름", "고유토큰", "개인링크(직접 접속)", "비밀번호(4자리)", "공통주소", "카톡 발송용 문구"]


def build_distribution_xlsx(
    rows: list[dict],
    *,
    base_url: str = DEFAULT_BASE_URL,
    generated_at: str | None = None,
) -> bytes:
    """학생별 연번·학교·이름·비번(4자리)·공통주소·카톡 문구 배포표.

    rows: [{seq, school, name, token, password}] — password 원문은 이 파일(로컬 보관)에만 들어간다.
    B2(기본 주소)를 바꾸면 개인링크(E열)·공통주소(G열)·카톡 문구(H열)가 자동으로 다시 계산된다.
    학생은 이제 **공통 주소**로 들어가 학교·이름·비밀번호(4자리)만 입력하면 된다(?t= 링크도 계속 동작).
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "배포용"
    last_col = 8

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    ws["A1"] = "2027학년도 횡성인재육성관 수시 결과 입력 — 비밀번호(4자리)·공통주소 배포표"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    ws["A2"] = "기본 주소"
    ws["A2"].font = BOLD_FONT
    ws["A2"].alignment = CENTER
    ws["B2"] = base_url
    ws["B2"].font = Font(name="맑은 고딕", size=10, bold=True, color="92400E")
    ws["B2"].fill = INPUT_FILL
    ws["B2"].border = BORDER
    ws["B2"].alignment = Alignment(horizontal="left", vertical="center")
    ws["C2"] = "← 이 칸(노란색)의 주소를 바꾸면 아래 공통주소·개인링크·카톡 문구가 한 번에 바뀝니다."
    ws["C2"].font = NOTE_FONT
    ws["C2"].alignment = Alignment(horizontal="left", vertical="center")
    ws.merge_cells(start_row=2, start_column=3, end_row=2, end_column=last_col)

    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=last_col)
    ws["A3"] = (
        "※ 공통주소(G열)와 카톡 문구(H열)는 수식입니다. 학생에게 보낼 때는 카톡 문구 칸을 복사해 그대로 붙여넣으세요. "
        "학생은 공통주소로 들어가 학교·이름·비밀번호(4자리)만 입력하면 본인 대학지원현황표가 열립니다. "
        "이 파일에는 학생 이름·비번이 있으니 공유하거나 GitHub에 올리지 말고 로컬에만 보관하세요."
    )
    ws["A3"].font = NOTE_FONT

    _header_row(ws, 5, DIST_HEADERS, height=24)

    first_data = 6
    for i, row in enumerate(rows):
        r = first_data + i
        ws.cell(row=r, column=1, value=row.get("seq", i + 1)).alignment = CENTER
        ws.cell(row=r, column=2, value=row.get("school", "")).alignment = CENTER
        ws.cell(row=r, column=3, value=row.get("name", "")).alignment = CENTER
        ws.cell(row=r, column=4, value=row.get("token", "")).alignment = CENTER
        ws.cell(row=r, column=5, value=f'=IF($B$2="","",{_base_url_formula("$B$2")}&"/?t="&D{r})').alignment = LEFT
        ws.cell(row=r, column=6, value=row.get("password", "")).alignment = CENTER
        ws.cell(row=r, column=6).font = Font(name="맑은 고딕", size=11, bold=True, color="92400E")
        ws.cell(row=r, column=7, value=f'=IF($B$2="","",{_base_url_formula("$B$2")})').alignment = LEFT
        ws.cell(row=r, column=8, value=(
            '="[횡성인재육성관 2027학년도 수시 결과 입력 안내]"&CHAR(10)'
            '&"아래 주소로 들어가 학교·이름·비밀번호(4자리)를 입력하면 본인의 대학지원현황표가 열립니다."&CHAR(10)'
            '&"지원한 대학별로 결과(합격·추합·예비·불합격)와 예비번호, 최종등록을 골라 저장해 주세요."&CHAR(10)'
            '&"▶ 주소: "&G{r}&CHAR(10)'
            '&"▶ 본인 확인: 학교 "&B{r}&" / 이름 "&C{r}&" / 비밀번호 "&F{r}&CHAR(10)'
            '&"※ 결과가 바뀌면 같은 주소로 다시 들어가 고칠 수 있습니다. 비밀번호는 본인만 사용해 주세요."'
        ).format(r=r))
        ws.cell(row=r, column=8).alignment = LEFT_TOP
        for c in range(1, last_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            if c not in (6, 8):
                cell.font = BODY_FONT
        ws.row_dimensions[r].height = 96
    last_row = first_data + len(rows) - 1
    if rows:
        ws.auto_filter.ref = f"A5:H{last_row}"
    ws.freeze_panes = "A6"
    _set_widths(ws, [6, 11, 11, 20, 32, 13, 30, 92])

    # ── 시트 2: 안내 ────────────────────────────────────────────────────
    ws2 = wb.create_sheet("안내")
    guide = [
        ("2027학년도 횡성인재육성관 수시 결과 입력 — 비밀번호(4자리)·공통주소 배포표 사용 안내", TITLE_FONT),
        ("", None),
        (f"1. '배포용' 시트 B2(기본 주소)에 실제 주소가 들어 있습니다(기본값 {DEFAULT_BASE_URL}).", BODY_FONT),
        ("   · 주소가 바뀌면 B2만 고치세요. G열 공통주소·E열 개인링크·H열 카톡 문구가 자동으로 바뀝니다.", BODY_FONT),
        ("2. 학생 한 명에게 보낼 내용은 H열(카톡 발송용 문구)을 복사해 그대로 붙여넣으면 됩니다.", BODY_FONT),
        ("   · 학생은 공통 주소로 들어가 학교·이름·비밀번호(4자리)만 입력하면 본인 대학지원현황표가 열립니다.", BODY_FONT),
        ("   · 예전에 보낸 개인링크(?t=토큰, E열)도 그대로 동작합니다(토큰 + 학교·이름·비번 확인).", BODY_FONT),
        ("3. 비밀번호는 숫자 4자리입니다. DB에는 솔트 해시만 저장되므로 이 파일을 잃으면 다시 볼 수 없습니다.", BODY_FONT),
        ("   · 비번을 잊은 학생은 원장님 화면(?mode=admin) > '학생·링크 관리'에서 새 비번을 발급해 전달하세요.", BODY_FONT),
        ("   · 학생 전원을 한 번에 4자리로 바꾸려면 같은 화면의 '전체 비번 4자리 일괄 재발급'을 누르세요.", BODY_FONT),
        ("4. '값 미리보기(고정)' 시트는 수식 계산 전에도 내용을 확인할 수 있게 값을 그대로 적어 둔 사본입니다(자동 갱신 안 됨).", BODY_FONT),
        ("5. ⚠️ 이 파일에는 학생 실명·비번이 들어 있습니다. 공유 링크·클라우드 공개 폴더·GitHub에 올리지 마세요.", Font(name="맑은 고딕", size=10, bold=True, color="B91C1C")),
        ("", None),
        (f"생성 시각: {clock.fmt_full(generated_at or clock.now_iso())} (한국 시각) · 학생 {len(rows)}명", NOTE_FONT),
    ]
    for i, (text, font) in enumerate(guide, start=1):
        cell = ws2.cell(row=i, column=1, value=text)
        if font:
            cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
    _set_widths(ws2, [150])

    # ── 시트 3: 값 미리보기(고정) ───────────────────────────────────────
    ws3 = wb.create_sheet("값 미리보기(고정)")
    ws3["A1"] = "값 미리보기(고정) — B2 주소를 바꾸면 '배포용' 시트의 수식이 자동 갱신됩니다(이 시트는 사본)."
    ws3["A1"].font = NOTE_FONT
    _header_row(ws3, 3, ["연번", "학교", "이름", "비밀번호(4자리)", "공통주소", "개인링크(직접 접속)", "카톡 발송용 문구"], height=22)
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    for i, row in enumerate(rows):
        r = 4 + i
        link = f"{base}/?t={row.get('token','')}" if base else ""
        vals = [row.get("seq", i + 1), row.get("school", ""), row.get("name", ""), row.get("password", ""), base, link,
                kakao_message(row, base_url=base_url)]
        for c, v in enumerate(vals, start=1):
            cell = ws3.cell(row=r, column=c, value=v)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = LEFT_TOP if c == 7 else (LEFT if c in (5, 6) else CENTER)
        ws3.cell(row=r, column=4).font = Font(name="맑은 고딕", size=11, bold=True, color="92400E")
        ws3.row_dimensions[r].height = 96
    _set_widths(ws3, [6, 11, 11, 13, 30, 32, 92])

    wb.properties.title = "2027학년도 횡성인재육성관 수시 비밀번호(4자리)·공통주소 배포표"
    wb.properties.creator = "횡성인재육성관 수시 결과 입력 앱"
    return _xlsx_bytes(wb)


def build_links_xlsx(
    students: list[dict],
    *,
    base_url: str = DEFAULT_BASE_URL,
    stats_by_student: Mapping[str, Mapping[str, Any]] | None = None,
) -> bytes:
    """원장님 화면용 개인링크 목록(.xlsx) — 토큰·링크만 있고 비밀번호는 없다(DB에 해시만 저장)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "개인링크"
    ws["A1"] = "기본 주소"
    ws["A1"].font = BOLD_FONT
    ws["B1"] = base_url
    ws["B1"].fill = INPUT_FILL
    ws["B1"].border = BORDER
    ws["B1"].font = Font(name="맑은 고딕", size=10, bold=True, color="92400E")
    ws["C1"] = "← 바꾸면 개인링크 열이 자동으로 바뀝니다. (비밀번호는 보안상 이 파일에 없습니다 — 분실 시 관리자 화면에서 재발급)"
    ws["C1"].font = NOTE_FONT
    headers = ["연번", "학교", "이름", "구분", "상태", "고유토큰", "개인링크", "입력/지원", "최근 로그인", "최근 수정"]
    _header_row(ws, 3, headers, height=22)
    for i, s in enumerate(sorted(students, key=lambda x: int(x.get("seq") or 0))):
        r = 4 + i
        st = (stats_by_student or {}).get(s["id"], {})
        entered = f"{st.get('entered', 0)}/{st.get('total', 0)}" if st else ""
        vals = [
            int(s.get("seq") or 0),
            s.get("school", ""),
            s.get("name", ""),
            s.get("cohort") or parsing.COHORT_CURRENT,
            "활성" if s.get("active", True) else "중지",
            s.get("token", ""),
            f'=IF($B$1="","",{_base_url_formula("$B$1")}&"/?t="&F{r})',
            entered,
            clock.fmt_full(s.get("last_login_at")) or "",
            clock.fmt_full(s.get("updated_at")) or "",
        ]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = LEFT if c == 7 else CENTER
        if not s.get("active", True):
            ws.cell(row=r, column=5).font = Font(name="맑은 고딕", size=10, bold=True, color="B91C1C")
    ws.freeze_panes = "A4"
    if students:
        ws.auto_filter.ref = f"A3:J{3 + len(students)}"
    _set_widths(ws, [6, 11, 11, 7, 6, 20, 48, 10, 16, 16])
    wb.properties.title = "2027학년도 횡성인재육성관 수시 개인링크 목록"
    return _xlsx_bytes(wb)


# ════════════════════════════════════════════════════════════════════════
# 4) 원장님용 결과표 PDF (.pdf)
# ════════════════════════════════════════════════════════════════════════
PDF_COLS = ["연번", "성명", "학교", "대학별 등급", "대학", "전형", "학과", "결과", "예비번호", "최종등록"]
# A4 가로(297mm) - 좌우 여백 14mm×2 = 269mm 안에 들어가게
PDF_COL_WIDTHS_MM = [11, 22, 21, 17, 34, 60, 43, 16, 19, 21]
PDF_TITLE = "2027학년도 횡성인재육성관 수시 결과 현황"
PDF_FONT_NAME = "SusiKorean"
_FONT_CACHE: dict[str, str] = {}
_ASSETS_DIR = Path(__file__).resolve().parent / "assets"

# 한글 폰트 후보(순서대로). (경로, ttc 서브폰트 번호) — 첫 번째는 저장소에 포함된 OFL 서브셋 폰트
_KOREAN_FONT_CANDIDATES: tuple[tuple[Path, int], ...] = (
    (_ASSETS_DIR / "NotoSansCJKkr-Regular-subset.ttf", 0),
    (Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"), 0),
    (Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"), 0),
    (Path("/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf"), 0),
    (Path("/usr/share/fonts/truetype/unfonts-core/UnDotum.ttf"), 0),
    (Path("/usr/share/fonts/truetype/noto/NotoSansCJKkr-Regular.ttf"), 0),
    (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 1),
    (Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"), 1),
    (Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"), 0),
    (Path("C:/Windows/Fonts/malgun.ttf"), 0),
)


def _korean_font_name() -> str:
    """한글 PDF용 폰트를 한 번만 등록하고 그 이름을 돌려준다.

    ① 저장소 `assets/` 의 서브셋 폰트 → ② 시스템 폰트(나눔·Noto·맑은 고딕 …) → ③ 최후에는
    ReportLab 내장 CID 폰트(HY고딕 — 미리보기 프로그램에 따라 글꼴 대체)를 쓴다.
    """
    cached = _FONT_CACHE.get(PDF_FONT_NAME)
    if cached:
        return cached
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = list(_KOREAN_FONT_CANDIDATES)
    for base in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if base.is_dir():
            for pattern in ("**/NotoSansCJKkr*-Regular.ttf", "**/NotoSansKR*-Regular.ttf", "**/NanumGothic.ttf"):
                for found in sorted(base.glob(pattern)):
                    candidates.append((found, 0))

    seen: set[str] = set()
    for path, index in candidates:
        key = f"{path}#{index}"
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        try:
            pdfmetrics.registerFont(TTFont(PDF_FONT_NAME, str(path), subfontIndex=index))
        except Exception:  # noqa: BLE001 - 다음 후보로 넘어간다(CFF 아웃라인 폰트 등)
            continue
        _FONT_CACHE[PDF_FONT_NAME] = PDF_FONT_NAME
        return PDF_FONT_NAME

    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
    _FONT_CACHE[PDF_FONT_NAME] = "HYGothic-Medium"
    return "HYGothic-Medium"


def _pdf_status_color(status: Any) -> str:
    return {
        STATUS_PASS: "#065F46",
        STATUS_EXTRA: "#1E40AF",
        STATUS_WAIT: "#92400E",
        STATUS_FAIL: "#64748B",
        STATUS_NONE: "#94A3B8",
    }.get(status if status in STATUS_LABELS else STATUS_NONE, "#334155")


def _pdf_final_color(final: Any) -> str:
    return {
        FINAL_ENROLL: "#065F46",
        FINAL_DECLINE: "#991B1B",
        FINAL_NONE: "#94A3B8",
    }.get(final if final in FINAL_LABELS else FINAL_NONE, "#334155")


def build_result_pdf(
    students: list[dict],
    applications: list[dict],
    *,
    title: str = PDF_TITLE,
    generated_at: str | None = None,
) -> bytes:
    """원장님용 전체 결과표(.pdf) — A4 가로 · 머리행 매 페이지 반복 · 요약 통계 포함."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    stamp = generated_at or clock.now_iso()
    rows = _student_rows(students, applications)
    stats = parsing.summarize_applications(rows, students)
    by_status = stats["by_status"]
    by_final = stats["by_final"]
    font = _korean_font_name()

    title_style = ParagraphStyle("susi_pdf_title", fontName=font, fontSize=16, leading=20,
                                 textColor=colors.HexColor("#16213A"), spaceAfter=2)
    sub_style = ParagraphStyle("susi_pdf_sub", fontName=font, fontSize=8.5, leading=12,
                               textColor=colors.HexColor("#475569"))
    stat_style = ParagraphStyle("susi_pdf_stat", fontName=font, fontSize=9.5, leading=13,
                                textColor=colors.HexColor("#92400E"))
    th_style = ParagraphStyle("susi_pdf_th", fontName=font, fontSize=8, leading=10,
                              textColor=colors.white, alignment=TA_CENTER)
    td_center = ParagraphStyle("susi_pdf_tdc", fontName=font, fontSize=7.5, leading=9.5,
                               textColor=colors.HexColor("#1F2937"), alignment=TA_CENTER, wordWrap="CJK")
    td_left = ParagraphStyle("susi_pdf_tdl", fontName=font, fontSize=7.5, leading=9.5,
                             textColor=colors.HexColor("#1F2937"), alignment=TA_LEFT, wordWrap="CJK")
    td_bold = ParagraphStyle("susi_pdf_tdb", parent=td_left, textColor=colors.HexColor("#0F172A"))
    td_muted = ParagraphStyle("susi_pdf_tdm", parent=td_center, textColor=colors.HexColor("#94A3B8"))

    def _status_style(code: str) -> ParagraphStyle:
        return ParagraphStyle(f"susi_pdf_st_{code or 'none'}", parent=td_center,
                              textColor=colors.HexColor(_pdf_status_color(code)))

    def _final_style(code: str) -> ParagraphStyle:
        return ParagraphStyle(f"susi_pdf_fe_{code or 'none'}", parent=td_center,
                              textColor=colors.HexColor(_pdf_final_color(code)))

    story: list = [Paragraph(xml_escape(str(title)), title_style)]
    story.append(Paragraph(xml_escape(
        f"기준: {clock.fmt_full(stamp)} (한국 시각) · 학생 {int(stats['students'])}명 · 지원 {int(stats['applications'])}건 · "
        f"입력완료 {int(stats['entered'])}건 ({stats['entered_pct']}%)"
    ), sub_style))
    story.append(Paragraph(xml_escape(
        f"합격 {by_status[STATUS_PASS]} · 추합 {by_status[STATUS_EXTRA]} · 예비 {by_status[STATUS_WAIT]} · "
        f"불합격 {by_status[STATUS_FAIL]} · 미입력 {by_status[STATUS_NONE]} · "
        f"최종등록 {by_final[FINAL_ENROLL]} · 등록포기 {by_final[FINAL_DECLINE]} · 미정 {by_final[FINAL_NONE]}"
    ), stat_style))
    story.append(Spacer(1, 5 * mm))

    if not rows:
        story.append(Paragraph(xml_escape("표시할 지원 건이 없습니다."), td_left))
    else:
        data: list[list] = [[Paragraph(xml_escape(h), th_style) for h in PDF_COLS]]
        for r in rows:
            seq = int(r.get("seq") or 0)
            grade = r.get("grade")
            grade_txt = f"{float(grade):.2f}" if grade not in (None, "") else "—"
            status = r.get("status") if r.get("status") in STATUS_LABELS else STATUS_NONE
            final = r.get("final_enroll") if r.get("final_enroll") in FINAL_LABELS else FINAL_NONE
            wait = str(r.get("waitlist_no") or "").strip() if status in (STATUS_WAIT, STATUS_EXTRA) else ""
            data.append([
                Paragraph(xml_escape(str(seq)), td_center),
                Paragraph(xml_escape(str(r.get("name") or "")), td_bold),
                Paragraph(xml_escape(str(r.get("school") or "")), td_center),
                Paragraph(xml_escape(grade_txt), td_muted if grade_txt == "—" else td_center),
                Paragraph(xml_escape(str(r.get("university") or "")), td_bold),
                Paragraph(xml_escape(str(r.get("track") or "")), td_left),
                Paragraph(xml_escape(str(r.get("department") or "")), td_left),
                Paragraph(xml_escape(STATUS_LABELS[status]), _status_style(status)),
                Paragraph(xml_escape(wait or "—"), td_center if wait else td_muted),
                Paragraph(xml_escape(FINAL_LABELS[final]), _final_style(final)),
            ])
        table = Table(data, colWidths=[w * mm for w in PDF_COL_WIDTHS_MM], repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16213A")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor("#16213A")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FB")]),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(table)

    def _on_page(canvas, doc_) -> None:
        canvas.saveState()
        page_w, _ = doc_.pagesize
        canvas.setFont(font, 7.5)
        canvas.setFillColor(colors.HexColor("#94A3B8"))
        canvas.drawString(14 * mm, 7.5 * mm, f"{title} · 기준 {clock.fmt_full(stamp)} (한국 시각)")
        canvas.drawRightString(page_w - 14 * mm, 7.5 * mm, f"{doc_.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=11 * mm,
        bottomMargin=14 * mm,
        title=title,
        author="횡성인재육성관 수시 결과 입력 앱",
    )
    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    return buf.getvalue()


def validate_pdf(data: bytes) -> dict:
    """PDF 바이트의 기본 무결성 점검 — 헤더·끝 표시·쪽 수."""
    out: dict[str, Any] = {"ok": False, "pages": 0, "errors": []}
    if not isinstance(data, (bytes, bytearray)) or not bytes(data).startswith(b"%PDF-"):
        out["errors"].append("PDF 헤더(%PDF-)가 없습니다.")
        return out
    raw = bytes(data)
    if b"%%EOF" not in raw[-2048:]:
        out["errors"].append("PDF 끝 표시(%%EOF)가 없습니다.")
    pages = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", raw))
    out["pages"] = pages
    if pages <= 0:
        out["errors"].append("페이지가 없습니다.")
    out["ok"] = not out["errors"]
    return out
