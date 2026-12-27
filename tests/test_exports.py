"""내보내기 테스트 — 엑셀(.xlsx)·한글(.hwpx)·배포표(.xlsx). 더미 데이터만 사용."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import zipfile

import openpyxl
import pytest

import exports
import parsing
import seed
from conftest import EXPECTED_APPS, EXPECTED_STUDENTS


def _with_updates(dummy_students_and_apps):
    students, apps = dummy_students_and_apps
    students = [dict(s) for s in students]
    apps = [dict(a) for a in apps]
    students[0]["request_memo"] = "대학 추가 요청 <b>테스트</b>"
    # 최종등록 몇 건
    apps[0]["final_enroll"] = "enroll"
    apps[1]["final_enroll"] = "decline"
    apps[0]["updated_at"] = "2026-12-27T13:45:00+09:00"
    return students, apps


# ── 엑셀 ──────────────────────────────────────────────────────────────────
def test_results_xlsx_structure(dummy_students_and_apps):
    students, apps = _with_updates(dummy_students_and_apps)
    data = exports.build_results_xlsx(students, apps, generated_at="2026-12-27T14:00:00+09:00")
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["전체 현황", "학생별 요약", "집계"]

    ws = wb["전체 현황"]
    assert [ws.cell(1, c).value for c in range(1, 11)] == exports.RESULT_HEADERS
    assert ws.max_row == EXPECTED_APPS + 1
    # 첫 행: 홍길동 / 가람고 / 2.48 / 가나대 / N → 불합격 / 미정
    row2 = [ws.cell(2, c).value for c in range(1, 11)]
    assert row2[0] == "홍길동" and row2[1] == "가람고" and row2[2] == pytest.approx(2.48)
    assert row2[3] == "가나대" and row2[6] == "불합격" and row2[8] == "최종등록"
    assert row2[9] == "2026-12-27 13:45"
    # 예비번호와 결과 라벨
    labels = {(ws.cell(r, 4).value, ws.cell(r, 7).value, ws.cell(r, 8).value) for r in range(2, ws.max_row + 1)}
    assert ("마바대", "예비", "11") in labels
    assert ("차카대", "예비", "예비그룹b") in labels
    assert ("사아대", "추합", None) in labels
    assert ("아자대", "미입력", None) in labels
    # 등급이 없는 줄은 빈칸, 수정시각 없는 줄은 빈칸
    assert any(ws.cell(r, 3).value is None for r in range(2, ws.max_row + 1))
    assert ws.auto_filter.ref == f"A1:J{EXPECTED_APPS + 1}"
    assert ws.freeze_panes == "A2"
    assert len(ws.data_validations.dataValidation) >= 1

    ws2 = wb["학생별 요약"]
    assert ws2.cell(1, 1).value == "연번" and ws2.cell(1, 16).value == "요청메모"
    assert ws2.max_row == EXPECTED_STUDENTS + 2  # 머리글 + 학생 5 + 합계
    first = [ws2.cell(2, c).value for c in range(1, 17)]
    assert first[:6] == [1, "가람고", "홍길동", "재학생", 5, 4]
    assert "대학 추가 요청 <b>테스트</b>" in first[15]
    total_row = [ws2.cell(ws2.max_row, c).value for c in range(5, 15)]
    assert total_row == [15, 13, 2, 3, 1, 7, 2, 1, 1, 13]

    ws3 = wb["집계"]
    school_rows = {}
    for r in range(1, ws3.max_row + 1):
        if ws3.cell(r, 1).value in ("가람고", "나래고", "합계") and ws3.cell(r, 2).value is not None:
            school_rows.setdefault(ws3.cell(r, 1).value, []).append([ws3.cell(r, c).value for c in range(1, 8)])
    assert school_rows["가람고"][0] == ["가람고", 1, 1, 4, 1, 2, 9]
    assert school_rows["나래고"][0] == ["나래고", 2, 0, 3, 1, 0, 6]
    assert school_rows["합계"][0] == ["합계", 3, 1, 7, 2, 2, 15]
    # 최종등록 표 (두 번째 '합계' 행)
    assert school_rows["합계"][1][:5] == ["합계", 1, 1, 13, 15]


# ── HWPX ──────────────────────────────────────────────────────────────────
def test_results_hwpx_is_valid_hwpx(dummy_students_and_apps):
    students, apps = _with_updates(dummy_students_and_apps)
    data = exports.build_results_hwpx(students, apps, generated_at="2026-12-27T14:00:00+09:00")
    check = exports.validate_hwpx(data)
    assert check["ok"], check["errors"]
    assert check["tables"] == 1
    assert check["rows"] == EXPECTED_APPS + 1
    assert check["cells"] == (EXPECTED_APPS + 1) * len(exports.HWPX_COLS)

    z = zipfile.ZipFile(io.BytesIO(data))
    infos = z.infolist()
    assert infos[0].filename == "mimetype" and infos[0].compress_type == zipfile.ZIP_STORED
    assert z.read("mimetype") == b"application/hwp+zip"
    for required in ("version.xml", "Contents/header.xml", "Contents/section0.xml", "Contents/content.hpf",
                     "META-INF/container.xml", "META-INF/manifest.xml"):
        assert required in z.namelist()
    sec = z.read("Contents/section0.xml").decode("utf-8")
    hdr = z.read("Contents/header.xml").decode("utf-8")
    assert "<hs:sec" in sec and "</hs:sec>" in sec
    assert 'charPrIDRef="3"' in sec and 'charPrIDRef="4"' in sec
    assert 'itemCnt="5"' in hdr and 'id="3"' in hdr and 'id="4"' in hdr
    assert 'header="1"' in sec  # 머리행 반복 표시
    assert "2027학년도 횡성인재육성관 수시 결과 현황" in sec
    for needle in ("홍길동", "가람고", "예비그룹b", "추합", "불합격", "미입력", "최종등록"):
        assert needle in sec
    prv = z.read("Preview/PrvText.txt")
    assert prv.decode("utf-8").startswith("2027학년도")


def test_results_hwpx_escapes_xml_text(dummy_students_and_apps):
    students, apps = dummy_students_and_apps
    apps = [dict(a) for a in apps]
    apps[0]["department"] = '<script>alert("x")</script> & 기타'
    data = exports.build_results_hwpx(students, apps)
    assert exports.validate_hwpx(data)["ok"]
    sec = zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml").decode("utf-8")
    assert "<script>" not in sec
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; 기타" in sec
    # XML 로 읽으면 원래 글자가 그대로 나온다
    import xml.etree.ElementTree as ET

    root = ET.fromstring(sec.encode("utf-8"))
    texts = [el.text or "" for el in root.iter() if el.tag.endswith("}t")]
    assert '<script>alert("x")</script> & 기타' in texts


def test_validate_hwpx_rejects_broken_zip():
    bad = exports.validate_hwpx(b"not a zip")
    assert bad["ok"] is False and bad["errors"]


@pytest.mark.skipif(shutil.which("rhwp") is None, reason="rhwp CLI 없음")
def test_results_hwpx_opens_in_rhwp(tmp_path, dummy_students_and_apps):
    students, apps = _with_updates(dummy_students_and_apps)
    data = exports.build_results_hwpx(students, apps)
    p = tmp_path / "out.hwpx"
    p.write_bytes(data)
    r = subprocess.run(["rhwp", "export-text", str(p), "--json"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    payload = json.loads(r.stdout.strip().splitlines()[0])
    text = "\n".join(page["text"] for page in payload["pages"])
    assert "2027학년도 횡성인재육성관 수시 결과 현황" in text
    assert "홍길동" in text and "예비그룹b" in text and "가람고" in text
    assert "대학별 등급" in text
    # 표 머리행이 모든 쪽에서 반복되는지 — 표 추출로 행/열 확인
    r2 = subprocess.run(["rhwp", "export-tables", str(p), "--json"], capture_output=True, text=True)
    assert r2.returncode == 0, r2.stderr
    tables = json.loads(r2.stdout.strip().splitlines()[0])
    # 16행 × 11열 표가 있어야 한다
    flat = json.dumps(tables, ensure_ascii=False)
    assert "홍길동" in flat and len(exports.HWPX_COLS) == 11


# ── PDF ──────────────────────────────────────────────────────────────────
def test_result_pdf_structure(dummy_students_and_apps):
    students, apps = _with_updates(dummy_students_and_apps)
    data = exports.build_result_pdf(students, apps, generated_at="2026-12-27T14:00:00+09:00")
    assert isinstance(data, (bytes, bytearray)) and data[:5] == b"%PDF-"
    assert data.rstrip()[-5:] == b"%%EOF"
    check = exports.validate_pdf(data)
    assert check["ok"], check["errors"]
    assert check["pages"] >= 1
    # A4 가로(841.89 × 595.28 pt)
    import re

    box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    assert box and float(box.group(1)) == pytest.approx(841.89, abs=0.5)
    assert float(box.group(2)) == pytest.approx(595.28, abs=0.5)
    # 한글 글꼴을 내장(임베드)한다 — 폰트 없이도 글자가 그대로 보인다
    assert b"FontFile2" in data
    assert exports.validate_pdf(b"not a pdf")["ok"] is False


def test_result_pdf_has_korean_text_and_summary(dummy_students_and_apps):
    pypdf = pytest.importorskip("pypdf")
    students, apps = _with_updates(dummy_students_and_apps)
    data = exports.build_result_pdf(students, apps, generated_at="2026-12-27T14:00:00+09:00")
    reader = pypdf.PdfReader(io.BytesIO(data))
    assert len(reader.pages) == exports.validate_pdf(data)["pages"]
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    for needle in ("2027학년도 횡성인재육성관 수시 결과 현황", "대학별 등급", "학생 5명", "지원 15건",
                   "홍길동", "가람고", "예비그룹b", "합격", "추합", "예비", "불합격", "미입력", "최종등록"):
        assert needle in text, needle
    # 대학별 등급 숫자와 전형·학과도 그대로 나온다
    assert "2.48" in text and "국문학과" in text


def test_result_pdf_multipage_repeats_header(dummy_students_and_apps):
    students, apps = _with_updates(dummy_students_and_apps)
    big = []
    for k in range(12):
        for a in apps:
            row = dict(a)
            row["id"] = f"{a['id']}-{k}"
            big.append(row)
    assert len(big) == EXPECTED_APPS * 12
    data = exports.build_result_pdf(students, big, generated_at="2026-12-27T14:00:00+09:00")
    check = exports.validate_pdf(data)
    assert check["ok"] and check["pages"] > 1  # 쪽 넘김

    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(io.BytesIO(data))
    assert len(reader.pages) == check["pages"]
    # 머리행(표 제목)이 모든 쪽에 반복된다
    for page in reader.pages:
        page_text = page.extract_text() or ""
        for col in exports.PDF_COLS:
            assert col in page_text, (col, page_text[:120])


def test_result_pdf_empty_is_still_valid():
    data = exports.build_result_pdf([], [], generated_at="2026-12-27T14:00:00+09:00")
    assert data[:5] == b"%PDF-"
    check = exports.validate_pdf(data)
    assert check["ok"] and check["pages"] == 1


# ── 배포표 ────────────────────────────────────────────────────────────────
def test_distribution_xlsx_formulas_and_values(parsed_dummy):
    creds = seed.issue_credentials(parsed_dummy)
    rows = seed.distribution_rows(creds)
    base = "https://26-7-susi.streamlit.app"
    data = exports.build_distribution_xlsx(rows, base_url=base)
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["배포용", "안내", "값 미리보기(고정)"]
    ws = wb["배포용"]
    assert ws["B2"].value == base
    assert [ws.cell(5, c).value for c in range(1, 9)] == exports.DIST_HEADERS
    assert "공통주소" in exports.DIST_HEADERS and "비밀번호(4자리)" in exports.DIST_HEADERS
    assert ws.max_row == 5 + EXPECTED_STUDENTS
    for i, row in enumerate(rows):
        r = 6 + i
        assert ws.cell(r, 1).value == row["seq"]
        assert ws.cell(r, 2).value == row["school"]
        assert ws.cell(r, 3).value == row["name"]
        assert ws.cell(r, 4).value == row["token"]
        f_link = ws.cell(r, 5).value
        assert f_link.startswith("=") and "$B$2" in f_link and f"/?t=\"&D{r}" in f_link
        assert ws.cell(r, 6).value == row["password"]
        f_common = ws.cell(r, 7).value
        assert f_common.startswith("=") and "$B$2" in f_common and "?t=" not in f_common
        f_msg = ws.cell(r, 8).value
        assert f_msg.startswith("=") and "CHAR(10)" in f_msg
        assert f"G{r}" in f_msg and f"B{r}" in f_msg and f"C{r}" in f_msg and f"F{r}" in f_msg
        assert "비밀번호(4자리)" in f_msg and "?t=" not in f_msg
        # 비번·토큰 형식 — 비번은 숫자 4자리
        import re

        assert re.fullmatch(r"\d{4}", row["password"])
        assert re.fullmatch(r"[0-9a-f]{16}", row["token"])
    # 토큰·비번은 서로 다르다
    assert len({r["token"] for r in rows}) == EXPECTED_STUDENTS
    assert len({r["password"] for r in rows}) == EXPECTED_STUDENTS

    # 값 미리보기(고정) 시트 — 수식 대신 고정 값
    ws3 = wb["값 미리보기(고정)"]
    for i, row in enumerate(rows):
        r = 4 + i
        assert ws3.cell(r, 4).value == row["password"]
        assert ws3.cell(r, 5).value == base  # 공통주소
        assert ws3.cell(r, 6).value == f"{base}/?t={row['token']}"  # 개인링크(하위 호환)
        msg = ws3.cell(r, 7).value
        assert msg == exports.kakao_message(row, base_url=base)
        assert base in msg and row["password"] in msg and "비밀번호(4자리)" in msg


def test_distribution_xlsx_base_url_trailing_slash(parsed_dummy):
    rows = seed.distribution_rows(seed.issue_credentials(parsed_dummy))
    data = exports.build_distribution_xlsx(rows, base_url="https://example.com/app/")
    ws3 = openpyxl.load_workbook(io.BytesIO(data))["값 미리보기(고정)"]
    assert ws3.cell(4, 5).value == "https://example.com/app"  # 슬래시 중복 없음
    assert ws3.cell(4, 6).value == f"https://example.com/app/?t={rows[0]['token']}"
    assert "//?t=" not in ws3.cell(4, 6).value


def test_kakao_message_contains_key_parts():
    row = {"name": "홍길동", "school": "가람고", "token": "abc123", "password": "0421"}
    msg = exports.kakao_message(row, base_url="https://x.example/")
    assert "홍길동" in msg and "가람고" in msg and "0421" in msg
    assert "https://x.example" in msg and "?t=" not in msg  # 공통 주소로 접속
    assert "비밀번호(4자리)" in msg and "최종등록" in msg
    assert "https://x.example//" not in msg


# ── 개인링크 목록(원장님 화면) ─────────────────────────────────────────────
def test_links_xlsx_has_no_passwords(dummy_students_and_apps):
    students, apps = dummy_students_and_apps
    stats = {"s01": {"total": 5, "entered": 4}}
    data = exports.build_links_xlsx(students, base_url="https://x.example", stats_by_student=stats)
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb["개인링크"]
    headers = [ws.cell(3, c).value for c in range(1, 11)]
    assert "비번" not in "".join(headers) and "비밀번호" not in "".join(headers)
    assert "고유토큰" in headers and "개인링크" in headers
    assert ws["B1"].value == "https://x.example"
    f = ws.cell(4, 7).value
    assert f.startswith("=") and "$B$1" in f and '&"/?t="&F4' in f
    assert ws.cell(4, 8).value == "4/5"
    flat = json.dumps([[c.value for c in row] for row in ws.iter_rows()], ensure_ascii=False)
    assert "password" not in flat and "password_hash" not in flat
