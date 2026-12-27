"""원장님 화면(?mode=admin) — 결과표 조회·필터·정렬, 학생별 요약, 직접 수정,
엑셀(.xlsx)·한글(.hwpx)·PDF(.pdf) 다운로드, 학생·링크 관리(토큰/비번 재발급·전체 비번 4자리 일괄 재발급), 엑셀 일괄 업로드.

비밀번호(ADMIN_PASSWORD)는 st.secrets → 환경변수 순서로 읽고, 미설정이면 fail-closed(로그인 불가).
"""

from __future__ import annotations

import hashlib
from html import escape
from typing import Any, Iterable, Mapping

import pandas as pd
import streamlit as st

import auth
import clock
import exports
import importer
import parsing
from parsing import (
    FINAL_DECLINE,
    FINAL_ENROLL,
    FINAL_LABELS,
    FINAL_NONE,
    FINAL_ORDER,
    STATUS_EXTRA,
    STATUS_FAIL,
    STATUS_LABELS,
    STATUS_NONE,
    STATUS_PASS,
    STATUS_SORT_ORDER,
    STATUS_WAIT,
)

ADMIN_OK_KEY = "susi_admin_ok"
ADMIN_LOCK_KEY = "admin"
VIEW_TABLE = "전체 표"
VIEW_SUMMARY = "학생별 요약"
VIEW_EDIT = "✏️ 직접 수정"
VIEW_MODES = (VIEW_TABLE, VIEW_SUMMARY, VIEW_EDIT)
SORT_MODES = (
    "원천 순서",
    "합격 → 추합 → 예비 → 불합격 → 미입력",
    "학교 → 이름 → 원천 순서",
    "최근 수정 먼저",
)
STATUS_FILTER_LABELS = ["합격", "추합", "예비", "불합격", "미입력"]
FINAL_FILTER_LABELS = ["최종등록", "등록포기", "미정"]

MODE_LABELS = {
    importer.MODE_OVERWRITE: "엑셀 값 우선 반영 (엑셀에 값이 적힌 칸만 덮어쓰기 — 엑셀 빈칸은 건드리지 않음)",
    importer.MODE_FILL: "DB의 빈 칸만 엑셀 값으로 채우기 (학생이 이미 입력한 결과는 그대로)",
    importer.MODE_PREVIEW: "미리보기만 (DB에 반영하지 않음)",
}


# ════════════════════════════════════════════════════════════════════════
# 순수 함수 — 필터·정렬·요약·HTML (테스트 대상)
# ════════════════════════════════════════════════════════════════════════
def _status_code(value: Any) -> str:
    return value if value in STATUS_LABELS else STATUS_NONE


def _final_code(value: Any) -> str:
    return value if value in FINAL_LABELS else FINAL_NONE


def filter_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    schools: Iterable[str] | None = None,
    status_labels: Iterable[str] | None = None,
    final_labels: Iterable[str] | None = None,
    query: str = "",
) -> list[dict]:
    """학교·상태(한글 라벨)·최종등록(한글 라벨)·검색어 필터. 빈 목록/빈 문자열은 '전체'."""
    school_set = {str(s) for s in (schools or []) if str(s)}
    status_set = {parsing.LABEL_TO_STATUS[l] for l in (status_labels or []) if l in parsing.LABEL_TO_STATUS}
    final_set = {parsing.LABEL_TO_FINAL[l] for l in (final_labels or []) if l in parsing.LABEL_TO_FINAL}
    q = str(query or "").strip().casefold()
    out: list[dict] = []
    for r in rows:
        if school_set and str(r.get("school") or "") not in school_set:
            continue
        if status_set and _status_code(r.get("status")) not in status_set:
            continue
        if final_set and _final_code(r.get("final_enroll")) not in final_set:
            continue
        if q:
            hay = " ".join(
                str(r.get(k) or "") for k in ("name", "school", "cohort", "university", "track", "department", "waitlist_no")
            ).casefold()
            if q not in hay:
                continue
        out.append(dict(r))
    return out


def sort_rows(rows: Iterable[Mapping[str, Any]], mode: str = SORT_MODES[0]) -> list[dict]:
    items = [dict(r) for r in rows]
    base_key = lambda r: (int(r.get("seq") or 0), int(r.get("sort_order") or 0), str(r.get("id") or ""))
    if mode == SORT_MODES[1]:
        items.sort(key=lambda r: (STATUS_SORT_ORDER.get(_status_code(r.get("status")), 4), *base_key(r)))
    elif mode == SORT_MODES[2]:
        items.sort(key=lambda r: (str(r.get("school") or ""), str(r.get("name") or ""), *base_key(r)))
    elif mode == SORT_MODES[3]:
        def _ts(r):
            dt = clock.parse_ts(r.get("updated_at"))
            return -(dt.timestamp() if dt else 0)

        items.sort(key=lambda r: (_ts(r), *base_key(r)))
    else:
        items.sort(key=base_key)
    return items


def student_summary_rows(students: Iterable[Mapping[str, Any]], applications: Iterable[Mapping[str, Any]]) -> list[dict]:
    """학생별 집계 한 줄씩."""
    apps = list(applications)
    by_student: dict[str, list[dict]] = {}
    for a in apps:
        by_student.setdefault(str(a.get("student_id")), []).append(dict(a))
    out: list[dict] = []
    for s in sorted(students, key=lambda x: int(x.get("seq") or 0)):
        mine = by_student.get(str(s["id"]), [])
        row = {
            "student_id": s["id"],
            "seq": int(s.get("seq") or 0),
            "school": s.get("school") or "",
            "name": s.get("name") or "",
            "cohort": s.get("cohort") or parsing.COHORT_CURRENT,
            "active": bool(s.get("active", True)),
            "request_memo": s.get("request_memo") or "",
            "total": len(mine),
            "entered": 0,
            "pass": 0,
            "extra": 0,
            "wait": 0,
            "fail": 0,
            "none": 0,
            "enroll": 0,
            "decline": 0,
            "final_none": 0,
            "updated_at": None,
            "latest_dt": None,
        }
        for a in mine:
            st_code = _status_code(a.get("status"))
            row[st_code or "none"] += 1
            if st_code != STATUS_NONE:
                row["entered"] += 1
            f_code = _final_code(a.get("final_enroll"))
            row[{FINAL_ENROLL: "enroll", FINAL_DECLINE: "decline", FINAL_NONE: "final_none"}[f_code]] += 1
            dt = clock.parse_ts(a.get("updated_at"))
            if dt and (row["latest_dt"] is None or dt > row["latest_dt"]):
                row["latest_dt"] = dt
                row["updated_at"] = a.get("updated_at")
        out.append(row)
    return out


def _badge_status(code: str) -> str:
    code = _status_code(code)
    return f'<span class="badge badge-{code or "none"}">{escape(STATUS_LABELS[code])}</span>'


def _badge_final(code: str) -> str:
    code = _final_code(code)
    cls = {FINAL_ENROLL: "enroll", FINAL_DECLINE: "decline", FINAL_NONE: "finalnone"}[code]
    return f'<span class="badge badge-{cls}">{escape(FINAL_LABELS[code])}</span>'


def summary_cards_html(stats: Mapping[str, Any]) -> str:
    bs = stats["by_status"]
    bf = stats["by_final"]
    cards = [
        ("총 학생", stats["students"], "명", "stat-navy", ""),
        ("총 지원", stats["applications"], "건", "stat-navy", ""),
        ("입력완료", stats["entered"], f"건 · {stats['entered_pct']}%", "stat-green", ""),
        ("미입력", stats["unentered"], "건", "stat-amber", ""),
        ("합격", bs[STATUS_PASS], "건", "stat-green", ""),
        ("추합", bs[STATUS_EXTRA], "건", "stat-blue", ""),
        ("예비", bs[STATUS_WAIT], "건", "stat-amber", ""),
        ("불합격", bs[STATUS_FAIL], "건", "stat-slate", ""),
        ("최종등록", bf[FINAL_ENROLL], "건", "stat-green", f"등록포기 {bf[FINAL_DECLINE]} · 미정 {bf[FINAL_NONE]}"),
    ]
    parts = ['<div class="cards-grid">']
    for label, value, unit, cls, sub in cards:
        sub_html = f'<div class="sub">{escape(sub)}</div>' if sub else ""
        parts.append(
            f'<div class="stat {cls}"><div class="lab">{escape(label)}</div>'
            f'<div class="num">{int(value)}<span style="font-size:11px;font-weight:800;color:#94a3b8;margin-left:2px">{escape(unit)}</span></div>'
            f"{sub_html}</div>"
        )
    parts.append("</div>")
    return "".join(parts)


def admin_table_html(rows: Iterable[Mapping[str, Any]]) -> str:
    """원장님 전체 결과표(대학별 등급 포함) — HTML 표."""
    rows = list(rows)
    if not rows:
        return '<div class="empty-note">조건에 맞는 지원 건이 없습니다.</div>'
    headers = ["연번", "성명", "학교", "대학별 등급", "대학", "전형", "학과", "결과", "예비번호", "최종등록", "수정시각"]
    out = ['<div class="table-wrap"><table class="susi"><thead><tr>']
    out += [f"<th>{escape(h)}</th>" for h in headers]
    out.append("</tr></thead><tbody>")
    for r in rows:
        seq = int(r.get("seq") or 0)
        cls = ' class="grp-b"' if seq % 2 == 0 else ""
        grade = r.get("grade")
        grade_txt = f"{float(grade):.2f}" if grade not in (None, "") else "—"
        wait = str(r.get("waitlist_no") or "")
        updated = clock.fmt_short(r.get("updated_at")) or "—"
        out.append(
            f"<tr{cls}>"
            f'<td class="c">{seq}</td>'
            f'<td class="name">{escape(str(r.get("name") or ""))}</td>'
            f'<td class="c">{escape(str(r.get("school") or ""))}</td>'
            f'<td class="grade">{escape(grade_txt)}</td>'
            f'<td class="l" style="font-weight:700;white-space:nowrap">{escape(str(r.get("university") or ""))}</td>'
            f'<td class="l">{escape(str(r.get("track") or ""))}</td>'
            f'<td class="l">{escape(str(r.get("department") or ""))}</td>'
            f'<td class="c">{_badge_status(r.get("status"))}</td>'
            f'<td class="wl">{escape(wait) if wait else "—"}</td>'
            f'<td class="c">{_badge_final(r.get("final_enroll"))}</td>'
            f'<td class="ts">{escape(updated)}</td>'
            "</tr>"
        )
    out.append("</tbody></table></div>")
    return "".join(out)


def student_summary_html(summary_rows: Iterable[Mapping[str, Any]]) -> str:
    summary = list(summary_rows)
    if not summary:
        return '<div class="empty-note">조건에 맞는 학생이 없습니다.</div>'
    headers = ["연번", "학교", "성명", "구분", "지원", "입력", "합격", "추합", "예비", "불합격", "미입력",
               "최종등록", "등록포기", "미정", "최근수정", "요청메모"]
    out = ['<div class="table-wrap"><table class="susi"><thead><tr>']
    out += [f"<th>{escape(h)}</th>" for h in headers]
    out.append("</tr></thead><tbody>")
    totals = [0] * 14
    for r in summary:
        memo = str(r.get("request_memo") or "").strip()
        memo_txt = escape(memo) if memo else ""
        out.append(
            "<tr>"
            f'<td class="c">{int(r["seq"])}</td>'
            f'<td class="c">{escape(str(r["school"]))}</td>'
            f'<td class="name">{escape(str(r["name"]))}</td>'
            f'<td class="c">{escape(str(r["cohort"]))}</td>'
            f'<td class="c"><b>{int(r["total"])}</b></td>'
            f'<td class="c">{int(r["entered"])}</td>'
            f'<td class="c">{int(r["pass"])}</td>'
            f'<td class="c">{int(r["extra"])}</td>'
            f'<td class="c">{int(r["wait"])}</td>'
            f'<td class="c">{int(r["fail"])}</td>'
            f'<td class="c" style="{"color:#b45309;font-weight:800" if r["none"] else ""}">{int(r["none"])}</td>'
            f'<td class="c">{int(r["enroll"])}</td>'
            f'<td class="c">{int(r["decline"])}</td>'
            f'<td class="c">{int(r["final_none"])}</td>'
            f'<td class="ts">{escape(clock.fmt_short(r.get("updated_at")) or "—")}</td>'
            f'<td class="memo">{memo_txt}</td>'
            "</tr>"
        )
        vals = [r["total"], r["entered"], r["pass"], r["extra"], r["wait"], r["fail"], r["none"],
                r["enroll"], r["decline"], r["final_none"]]
        for i, v in enumerate(vals):
            totals[i] += int(v)
    out.append("</tbody><tfoot><tr>")
    out.append(
        f'<td colspan="4" class="c">합계 — 학생 {len(summary)}명</td>'
        f'<td class="c">{totals[0]}</td><td class="c">{totals[1]}</td><td class="c">{totals[2]}</td>'
        f'<td class="c">{totals[3]}</td><td class="c">{totals[4]}</td><td class="c">{totals[5]}</td>'
        f'<td class="c">{totals[6]}</td><td class="c">{totals[7]}</td><td class="c">{totals[8]}</td>'
        f'<td class="c">{totals[9]}</td><td></td><td></td>'
    )
    out.append("</tr></tfoot></table></div>")
    return "".join(out)


def links_table_html(students: Iterable[Mapping[str, Any]], summary_by_id: Mapping[str, Mapping[str, Any]]) -> str:
    students = sorted(students, key=lambda s: int(s.get("seq") or 0))
    if not students:
        return '<div class="empty-note">등록된 학생이 없습니다.</div>'
    headers = ["연번", "학교", "이름", "구분", "상태", "지원/입력", "최근 로그인", "최근 수정", "고유토큰"]
    out = ['<div class="table-wrap"><table class="susi"><thead><tr>']
    out += [f"<th>{escape(h)}</th>" for h in headers]
    out.append("</tr></thead><tbody>")
    for s in students:
        sm = summary_by_id.get(s["id"], {})
        active = bool(s.get("active", True))
        state = '<span class="badge badge-on">활성</span>' if active else '<span class="badge badge-off">중지</span>'
        entered = int(sm.get("entered", 0))
        total = int(sm.get("total", 0))
        prog = f"{entered}/{total}" + (" ✓" if total and entered == total else "")
        out.append(
            "<tr>"
            f'<td class="c">{int(s.get("seq") or 0)}</td>'
            f'<td class="c">{escape(str(s.get("school") or ""))}</td>'
            f'<td class="name">{escape(str(s.get("name") or ""))}</td>'
            f'<td class="c">{escape(str(s.get("cohort") or ""))}</td>'
            f'<td class="c">{state}</td>'
            f'<td class="c">{escape(prog)}</td>'
            f'<td class="ts">{escape(clock.fmt_short(s.get("last_login_at")) or "—")}</td>'
            f'<td class="ts">{escape(clock.fmt_short(sm.get("updated_at")) or "—")}</td>'
            f'<td class="ts" style="font-family:monospace">{escape(str(s.get("token") or ""))}</td>'
            "</tr>"
        )
    out.append("</tbody></table></div>")
    return "".join(out)


def admin_login_error(admin_password: str, limiter: auth.LoginLimiter) -> str | None:
    """관리자 비번 미설정이면 안내문(로그인 불가)."""
    if not str(admin_password or "").strip():
        return "ADMIN_PASSWORD 가 설정되지 않아 원장님 화면을 열 수 없습니다. Streamlit Secrets 에 ADMIN_PASSWORD 를 넣어 주세요."
    return None


# ════════════════════════════════════════════════════════════════════════
# 전체 비번 4자리 일괄 재발급
# ════════════════════════════════════════════════════════════════════════
BULK_PW_KEY = "admin_bulk_pw"


def bulk_pw_rows(issued: Iterable[Mapping[str, Any]]) -> list[dict]:
    """일괄 재발급 결과 → 배포표 행(연번·학교·이름·토큰·비밀번호)."""
    return [
        {
            "seq": int(r.get("seq") or 0),
            "school": r.get("school") or "",
            "name": r.get("name") or "",
            "token": r.get("token") or "",
            "password": r.get("password") or "",
        }
        for r in sorted(issued, key=lambda x: int(x.get("seq") or 0))
    ]


def _render_bulk_password_reset(store, base_url: str) -> None:
    """전체 학생 비번 4자리 일괄 재발급 — 확인 체크 → 실행 → 4자리 비번 배포표(.xlsx) 즉시 내려받기."""
    st.markdown('<div class="section-title">🔁 전체 비번 4자리 일괄 재발급</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="hint">예전 6자리 비번을 쓰고 있다면 여기서 <b>한 번에 4자리 숫자 비번</b>으로 바꿀 수 있습니다. '
        "누르는 즉시 <b>모든 학생의 기존 비번은 사용할 수 없게</b> 되고, 새 4자리 비번이 담긴 배포표(.xlsx)를 바로 내려받을 수 있습니다. "
        "(새 비번은 서로 겹치지 않게 발급되며, 화면에는 한 번만 보입니다.)</div>",
        unsafe_allow_html=True,
    )
    issued = st.session_state.get(BULK_PW_KEY)
    if issued:
        st.success(
            f"전체 학생 {len(issued)}명의 비밀번호를 4자리 숫자로 새로 발급했습니다. 기존 비밀번호는 이제 통하지 않습니다. "
            "아래 표·엑셀을 지금 받아 두세요 — 이 화면을 벗어나면 다시 볼 수 없습니다."
        )
        disp = pd.DataFrame(
            [
                {"연번": r["seq"], "학교": r["school"], "이름": r["name"], "비밀번호(4자리)": r["password"],
                 "공통주소": (base_url or "").rstrip("/")}
                for r in issued
            ]
        )
        st.dataframe(disp, hide_index=True, width="stretch")
        try:
            dist_bytes = exports.build_distribution_xlsx(bulk_pw_rows(issued), base_url=base_url)
        except Exception as exc:  # noqa: BLE001
            st.error(f"배포표를 만들지 못했습니다: {exc}")
        else:
            st.download_button(
                "📥 4자리 비번·공통주소 배포표(.xlsx) 내려받기",
                data=dist_bytes,
                file_name=f"2027_횡성인재_수시_비번_공통주소_배포표_{clock.timestamp_slug()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                key="dl_bulk_pw_xlsx",
            )
        if st.button("확인 · 비번 지우기", key="admin_clear_bulk_pw"):
            st.session_state.pop(BULK_PW_KEY, None)
            st.rerun()
        return

    confirm = st.checkbox(
        "전체 학생의 비밀번호를 4자리 숫자로 다시 발급합니다 (기존 비밀번호는 바로 사용할 수 없게 됩니다)",
        key="admin_confirm_bulk_pw",
    )
    if st.button("🔁 전체 비번 4자리 일괄 재발급", key="admin_bulk_reset_pw", type="primary", disabled=not confirm):
        with st.spinner("전체 학생 비밀번호를 4자리로 새로 발급하는 중…"):
            try:
                issued = store.reset_all_passwords()
            except Exception as exc:  # noqa: BLE001
                st.error(f"비밀번호를 일괄 재발급하지 못했습니다: {exc}")
            else:
                st.session_state[BULK_PW_KEY] = bulk_pw_rows(issued)
                st.session_state.pop("admin_flash_pw", None)
                st.rerun()


# ════════════════════════════════════════════════════════════════════════
# 캐시된 내보내기
# ════════════════════════════════════════════════════════════════════════
@st.cache_data(show_spinner=False, ttl=120)
def _cached_results_xlsx(students: list[dict], applications: list[dict]) -> bytes:
    return exports.build_results_xlsx(students, applications)


@st.cache_data(show_spinner=False, ttl=120)
def _cached_results_hwpx(students: list[dict], applications: list[dict]) -> bytes:
    return exports.build_results_hwpx(students, applications)


@st.cache_data(show_spinner=False, ttl=120)
def _cached_results_pdf(students: list[dict], applications: list[dict]) -> bytes:
    return exports.build_result_pdf(students, applications)


@st.cache_data(show_spinner=False, ttl=120)
def _cached_links_xlsx(students: list[dict], base_url: str, stats_sig: str) -> bytes:
    stats_by_student = {}
    if stats_sig:
        import json

        stats_by_student = json.loads(stats_sig)
    return exports.build_links_xlsx(students, base_url=base_url, stats_by_student=stats_by_student)


# ════════════════════════════════════════════════════════════════════════
# 화면
# ════════════════════════════════════════════════════════════════════════
def _admin_hero_html(stats: Mapping[str, Any], store_mode: str, stamp: str) -> str:
    mode_txt = "Supabase 실서버" if store_mode == "supabase" else "로컬 SQLite 데모"
    return (
        '<div class="hero">'
        "<div>"
        '<p class="hero-kicker">횡성인재육성관 · 원장님 화면</p>'
        "<h2>2027학년도 수시 결과 관리</h2>"
        f'<p class="hero-sub">저장소 <b>{escape(mode_txt)}</b> · 기준 {escape(stamp)} · 학생 <b>{stats["students"]}명</b> · 지원 <b>{stats["applications"]}건</b></p>'
        "</div>"
        '<div class="hero-right">입력 완료<br>'
        f'<b>{stats["entered"]}</b> / {stats["applications"]}</div>'
        "</div>"
    )


def _render_gate(admin_password: str, limiter: auth.LoginLimiter) -> None:
    st.markdown(
        '<div class="login-hero">'
        '<p class="lh-kicker">횡성인재육성관 · 원장님 화면</p>'
        "<h2>수시 결과 관리</h2>"
        '<p class="lh-sub">관리자 비밀번호를 입력하면 결과표·다운로드·<br>학생 링크 관리 화면이 열립니다.</p>'
        "</div>",
        unsafe_allow_html=True,
    )
    blocked = admin_login_error(admin_password, limiter)
    if blocked:
        st.error(blocked)
        return
    locked = limiter.locked_seconds(ADMIN_LOCK_KEY)
    with st.form("susi_admin_login_form"):
        pw = st.text_input("관리자 비밀번호", type="password", key="susi_admin_pw", autocomplete="current-password")
        submitted = st.form_submit_button("원장님 로그인", type="primary", width="stretch")
    if submitted:
        if locked > 0:
            st.error(f"연속 실패로 잠겼습니다. 약 {max(1, locked // 60)}분 뒤에 다시 시도해 주세요.")
        elif auth.admin_password_matches(admin_password, pw):
            limiter.reset(ADMIN_LOCK_KEY)
            st.session_state[ADMIN_OK_KEY] = True
            st.rerun()
        else:
            remaining = limiter.register_failure(ADMIN_LOCK_KEY)
            if remaining <= 0:
                st.error(f"관리자 비밀번호를 5회 연속 틀려 {limiter.lock_seconds // 60}분 동안 잠겼습니다.")
            else:
                st.error(f"관리자 비밀번호가 일치하지 않습니다. (남은 시도 {remaining}회)")


def render(store, admin_password: str, limiter: auth.LoginLimiter, base_url: str = exports.DEFAULT_BASE_URL) -> None:
    if not st.session_state.get(ADMIN_OK_KEY):
        _render_gate(admin_password, limiter)
        return

    ok, msg = store.health()
    if not ok:
        st.error(msg)
        return
    try:
        students = store.list_students()
        applications = store.list_all_applications()
    except Exception as exc:  # noqa: BLE001
        st.error(f"데이터를 불러오지 못했습니다: {exc}")
        return
    rows = parsing.join_records(students, applications)
    stats = parsing.summarize_applications(rows, students)
    summary_rows = student_summary_rows(students, applications)
    summary_by_id = {r["student_id"]: r for r in summary_rows}
    by_student_id = {s["id"]: s for s in students}
    ordered_students = sorted(students, key=lambda s: int(s.get("seq") or 0))

    hc1, hc2 = st.columns([6, 1], vertical_alignment="center")
    with hc1:
        st.markdown(_admin_hero_html(stats, store.mode, clock.now().strftime("%Y-%m-%d %H:%M")), unsafe_allow_html=True)
    with hc2:
        if st.button("🔄 새로고침", key="susi_admin_refresh", width="stretch"):
            st.rerun()
        if st.button("로그아웃", key="susi_admin_logout_btn", width="stretch"):
            st.session_state.pop(ADMIN_OK_KEY, None)
            st.rerun()

    if store.mode == "sqlite":
        st.warning(
            "지금은 로컬 SQLite 데모 모드입니다(데이터는 이 서버 프로세스 안에만 임시 저장). "
            "Streamlit Cloud Secrets 에 SUPABASE_URL · SUPABASE_SERVICE_ROLE_KEY 를 넣으면 실서버 Supabase 에 연결됩니다."
        )

    st.markdown(summary_cards_html(stats), unsafe_allow_html=True)

    tab_result, tab_download, tab_links, tab_upload = st.tabs(["📊 결과표", "⬇️ 다운로드", "👥 학생·링크 관리", "📥 엑셀 일괄 업로드"])

    # ══════════════════════ 결과표 ══════════════════════
    with tab_result:
        view = st.segmented_control(
            "보기 방식",
            options=list(VIEW_MODES),
            default=VIEW_TABLE,
            key="admin_view_mode",
            required=True,
            label_visibility="collapsed",
            wrap=True,
        )
        view = view if view in VIEW_MODES else VIEW_TABLE

        if view in (VIEW_TABLE, VIEW_SUMMARY):
            f1, f2, f3, f4, f5 = st.columns([1.0, 1.35, 1.15, 1.45, 1.25])
            with f1:
                sel_schools = st.multiselect("학교", sorted({str(r.get("school") or "") for r in rows if r.get("school")}), placeholder="전체 학교", key="admin_flt_school")
            with f2:
                sel_status = st.multiselect("결과 상태", STATUS_FILTER_LABELS, placeholder="전체 상태 (미입력 포함)", key="admin_flt_status")
            with f3:
                sel_final = st.multiselect("최종등록", FINAL_FILTER_LABELS, placeholder="전체", key="admin_flt_final")
            with f4:
                query = st.text_input("검색", placeholder="이름 · 학교 · 대학 · 전형 · 학과", key="admin_flt_query")
            with f5:
                sort_mode = st.selectbox("정렬", SORT_MODES, index=0, key="admin_sort_mode")
            filtered = filter_rows(rows, schools=sel_schools, status_labels=sel_status, final_labels=sel_final, query=query)
        else:
            filtered = rows

        if view == VIEW_TABLE:
            shown = sort_rows(filtered, sort_mode)
            st.markdown(
                f'<div class="count-line">표시 {len(shown)}건 / 전체 {len(rows)}건 · 정렬: {escape(sort_mode)} · ‘대학별 등급’ 포함(원장님 전용)</div>',
                unsafe_allow_html=True,
            )
            st.markdown(admin_table_html(shown), unsafe_allow_html=True)

        elif view == VIEW_SUMMARY:
            fsummary = student_summary_rows(students, filtered)
            st.markdown(f'<div class="count-line">학생 {len(fsummary)}명 · 지원 {len(filtered)}건</div>', unsafe_allow_html=True)
            st.markdown(student_summary_html(fsummary), unsafe_allow_html=True)
            with st.expander("📝 학생이 남긴 요청 메모 보기"):
                memo_students = [s for s in ordered_students if (s.get("request_memo") or "").strip()]
                if not memo_students:
                    st.caption("아직 남긴 요청 메모가 없습니다.")
                for s in memo_students:
                    st.markdown(
                        f"**{int(s.get('seq') or 0)}. {escape(str(s.get('school') or ''))} {escape(str(s.get('name') or ''))}** — "
                        f"{escape(str(s.get('request_memo') or ''))}",
                        unsafe_allow_html=True,
                    )

        else:  # 직접 수정
            st.markdown(
                '<div class="hint">학생 한 명을 고르면 그 학생의 지원 건을 표에서 바로 고칠 수 있습니다. '
                "고친 뒤 <b>변경사항 저장</b>을 누르면 최종 결과표·다운로드에 바로 반영됩니다.</div>",
                unsafe_allow_html=True,
            )
            if not ordered_students:
                st.info("등록된 학생이 없습니다.")
            else:
                ids = [s["id"] for s in ordered_students]
                labels = {s["id"]: f'{int(s.get("seq") or 0)}. {s.get("school", "")} {s.get("name", "")} ({s.get("cohort", "")})' for s in ordered_students}
                sel_id = st.selectbox("학생 선택", options=ids, format_func=lambda i: labels.get(i, i), key="admin_edit_student")
                s = by_student_id.get(sel_id)
                sapp = sorted([a for a in applications if a["student_id"] == sel_id], key=lambda a: int(a.get("sort_order") or 0))
                if s:
                    st.markdown(
                        f'**{int(s.get("seq") or 0)}. {escape(str(s.get("school") or ""))} {escape(str(s.get("name") or ""))}** '
                        f'· {escape(str(s.get("cohort") or ""))} · 지원 {len(sapp)}건'
                        + (f" · 📝 {escape(str(s['request_memo']))}" if (s.get("request_memo") or "").strip() else ""),
                        unsafe_allow_html=True,
                    )
                if not sapp:
                    st.info("이 학생의 지원 건이 없습니다.")
                else:
                    data = [
                        {
                            "결과": STATUS_LABELS.get(_status_code(a.get("status")), "미입력"),
                            "예비번호": str(a.get("waitlist_no") or ""),
                            "최종등록": FINAL_LABELS.get(_final_code(a.get("final_enroll")), "미정"),
                            "대학별 등급": (float(a["grade"]) if a.get("grade") not in (None, "") else None),
                            "대학": str(a.get("university") or ""),
                            "전형": str(a.get("track") or ""),
                            "학과": str(a.get("department") or ""),
                        }
                        for a in sapp
                    ]
                    df = pd.DataFrame(data)
                    rev_src = "|".join(f"{a['id']}:{a.get('status')}:{a.get('waitlist_no')}:{a.get('final_enroll')}:{a.get('updated_at')}" for a in sapp)
                    rev = hashlib.sha1(rev_src.encode("utf-8")).hexdigest()[:8]
                    edited = st.data_editor(
                        df,
                        key=f"admin_edit_{sel_id}_{rev}",
                        hide_index=True,
                        width="stretch",
                        num_rows="fixed",
                        disabled=["대학별 등급", "대학", "전형", "학과"],
                        column_config={
                            "결과": st.column_config.SelectboxColumn("결과", options=["미입력", "합격", "추합", "예비", "불합격"], required=True),
                            "예비번호": st.column_config.TextColumn("예비번호", help="숫자·문자 모두 가능 (예: 13 · 예비그룹b)", max_chars=parsing.WAITLIST_MAX_LEN),
                            "최종등록": st.column_config.SelectboxColumn("최종등록", options=["미정", "최종등록", "등록포기"], required=True),
                            "대학별 등급": st.column_config.NumberColumn("대학별 등급", format="%.2f", disabled=True),
                            "대학": st.column_config.TextColumn("대학", disabled=True),
                            "전형": st.column_config.TextColumn("전형", disabled=True),
                            "학과": st.column_config.TextColumn("학과", disabled=True),
                        },
                    )
                    if st.button("💾 변경사항 저장", key="admin_edit_save_btn", type="primary"):
                        changed = 0
                        errors: list[str] = []
                        for i, a in enumerate(sapp):
                            row_e = edited.iloc[i]
                            new_status = parsing.LABEL_TO_STATUS.get(str(row_e["결과"]), _status_code(a.get("status")))
                            new_final = parsing.LABEL_TO_FINAL.get(str(row_e["최종등록"]), _final_code(a.get("final_enroll")))
                            new_wait = parsing.clean_waitlist(row_e["예비번호"]) if new_status in (STATUS_WAIT, STATUS_EXTRA) else ""
                            old_status = _status_code(a.get("status"))
                            old_final = _final_code(a.get("final_enroll"))
                            old_wait = str(a.get("waitlist_no") or "")
                            is_changed = (new_status != old_status) or (new_final != old_final) or (
                                new_status in (STATUS_WAIT, STATUS_EXTRA) and new_wait != old_wait
                            )
                            if not is_changed:
                                continue
                            try:
                                kwargs: dict[str, Any] = {"status": new_status, "final_enroll": new_final}
                                if new_status in (STATUS_WAIT, STATUS_EXTRA):
                                    kwargs["waitlist_no"] = new_wait
                                store.update_application_admin(a["id"], **kwargs)
                                changed += 1
                            except Exception as exc:  # noqa: BLE001
                                errors.append(f"{a.get('university', '')} {a.get('department', '')}: {exc}")
                        if errors:
                            st.error("일부를 저장하지 못했습니다 · " + " / ".join(errors[:3]))
                        if changed:
                            st.success(f"{changed}건을 저장했습니다.")
                            st.rerun()
                        elif not errors:
                            st.info("변경된 내용이 없습니다.")

    # ══════════════════════ 다운로드 ══════════════════════
    with tab_download:
        st.markdown(
            '<div class="hint">지금 DB의 최신 내용으로 내려받습니다. 파일 이름에 시각(한국 시각)이 붙습니다.</div>',
            unsafe_allow_html=True,
        )
        stamp = clock.timestamp_slug()
        try:
            xlsx_bytes = _cached_results_xlsx(students, applications)
            hwpx_bytes = _cached_results_hwpx(students, applications)
            hwpx_check = exports.validate_hwpx(hwpx_bytes)
        except Exception as exc:  # noqa: BLE001
            st.error(f"파일을 만들지 못했습니다: {exc}")
        else:
            try:
                pdf_bytes = _cached_results_pdf(students, applications)
                pdf_check = exports.validate_pdf(pdf_bytes)
            except Exception as exc:  # noqa: BLE001
                pdf_bytes, pdf_check = None, {"ok": False, "pages": 0, "errors": [str(exc)]}

            d1, d2, d3 = st.columns(3)
            with d1:
                st.download_button(
                    "📥 엑셀(.xlsx) 내려받기",
                    data=xlsx_bytes,
                    file_name=f"2027_횡성인재_수시_결과_{stamp}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                    width="stretch",
                    key="dl_result_xlsx",
                )
                st.caption(f"{len(xlsx_bytes) / 1024:.0f} KB · 시트 3장 — ① 전체 현황(원천 형식+최종등록+수정시각) ② 학생별 요약 ③ 학교별·상태별 집계")
            with d2:
                st.download_button(
                    "📥 한글(.hwpx) 내려받기",
                    data=hwpx_bytes,
                    file_name=f"2027_횡성인재_수시_결과_{stamp}.hwpx",
                    mime="application/hwp+zip",
                    type="primary",
                    width="stretch",
                    key="dl_result_hwpx",
                )
                if hwpx_check.get("ok"):
                    st.caption(
                        f"{len(hwpx_bytes) / 1024:.0f} KB · A4 가로 · 표 {hwpx_check.get('tables', 0)}개 · 행 {hwpx_check.get('rows', 0)}개 · "
                        "ZIP/XML 무결성 확인됨 — 한글에서 바로 열립니다"
                    )
                else:
                    st.error("HWPX 무결성 문제: " + "; ".join(hwpx_check.get("errors", [])))
            with d3:
                if pdf_bytes:
                    st.download_button(
                        "📥 PDF(.pdf) 내려받기",
                        data=pdf_bytes,
                        file_name=f"2027_횡성인재_수시_결과_{stamp}.pdf",
                        mime="application/pdf",
                        type="primary",
                        width="stretch",
                        key="dl_result_pdf",
                    )
                    if pdf_check.get("ok"):
                        st.caption(
                            f"{len(pdf_bytes) / 1024:.0f} KB · A4 가로 · {pdf_check.get('pages', 0)}쪽 · 머리행 매 쪽 반복 · "
                            "한글 글꼴 내장 — 인쇄·저장용"
                        )
                    else:
                        st.error("PDF 무결성 문제: " + "; ".join(pdf_check.get("errors", [])))
                else:
                    st.error("PDF를 만들지 못했습니다: " + "; ".join(pdf_check.get("errors", [])))

    # ══════════════════════ 학생·링크 관리 ══════════════════════
    with tab_links:
        st.markdown(
            '<div class="hint">초기 비번은 DB에 <b>솔트 해시(PBKDF2)</b>로만 저장되어 이 화면에서 다시 볼 수 없습니다. '
            "학생은 <b>공통 주소</b>로 들어가 학교·이름·비밀번호(4자리)만 입력하면 본인 대학지원현황표가 열립니다. "
            "비번을 잊은 학생은 아래에서 <b>새 비번</b>을 발급해 전달하세요(새 비번은 발급 직후 한 번만 보입니다). "
            "개인링크는 <b>토큰</b>으로 만들어지며, 토큰을 새로 발급하면 기존에 보낸 링크는 곧바로 열리지 않습니다.</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="hint" style="margin-top:6px">공통 주소: <b>{(base_url or exports.DEFAULT_BASE_URL).rstrip("/")}</b> '
            "— 학생은 여기로 들어가 학교·이름·비밀번호 4자리를 입력합니다.</div>",
            unsafe_allow_html=True,
        )
        stats_sig = __import__("json").dumps(
            {sid: {"entered": r["entered"], "total": r["total"]} for sid, r in summary_by_id.items()}, ensure_ascii=False, sort_keys=True
        )
        try:
            links_xlsx = _cached_links_xlsx(students, base_url, stats_sig)
        except Exception as exc:  # noqa: BLE001
            st.error(f"개인링크 목록을 만들지 못했습니다: {exc}")
        else:
            st.download_button(
                "📥 개인링크 목록(.xlsx · 비번 없음) 내려받기",
                data=links_xlsx,
                file_name=f"2027_횡성인재_수시_개인링크_목록_{clock.timestamp_slug()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="dl_links_xlsx",
            )
        st.markdown(links_table_html(ordered_students, summary_by_id), unsafe_allow_html=True)

        _render_bulk_password_reset(store, base_url)

        if ordered_students:
            ids = [s["id"] for s in ordered_students]
            labels = {s["id"]: f'{int(s.get("seq") or 0)}. {s.get("school", "")} {s.get("name", "")}' for s in ordered_students}
            sel_id = st.selectbox("학생 선택 — 링크·비번 관리", options=ids, format_func=lambda i: labels.get(i, i), key="admin_link_student")
            s = by_student_id.get(sel_id)
            if s:
                base = (base_url or "").rstrip("/")
                link = f"{base}/?t={s.get('token', '')}"
                state_txt = "활성" if s.get("active", True) else "중지됨"
                st.markdown(
                    f'**{int(s.get("seq") or 0)}. {escape(str(s.get("school") or ""))} {escape(str(s.get("name") or ""))}** '
                    f'· 상태 <b>{state_txt}</b> · 최근 로그인 {escape(clock.fmt_short(s.get("last_login_at")) or "기록 없음")} '
                    f'· 입력 {summary_by_id.get(sel_id, {}).get("entered", 0)}/{summary_by_id.get(sel_id, {}).get("total", 0)}건',
                    unsafe_allow_html=True,
                )
                st.code(link, language=None)

                flash_pw = st.session_state.get("admin_flash_pw")
                if flash_pw and flash_pw.get("id") == sel_id:
                    st.success(
                        f"🔑 {flash_pw.get('name', '')} 학생의 새 비번이 발급되었습니다. 이 화면을 벗어나면 다시 볼 수 없습니다 — 지금 학생에게 전달하세요."
                    )
                    st.code(flash_pw["password"], language=None)
                    if st.button("확인 · 비번 지우기", key="admin_clear_flash_pw"):
                        st.session_state.pop("admin_flash_pw", None)
                        st.rerun()
                flash_tok = st.session_state.get("admin_flash_token")
                if flash_tok and flash_tok.get("id") == sel_id:
                    st.info("🔗 새 토큰이 발급되었습니다. 기존 링크는 이제 열리지 않습니다 — 새 링크를 학생에게 다시 보내세요.")
                    st.code(f"{base}/?t={flash_tok['token']}", language=None)
                    if st.button("확인 · 새 링크 지우기", key="admin_clear_flash_tok"):
                        st.session_state.pop("admin_flash_token", None)
                        st.rerun()

                a1, a2, a3 = st.columns(3)
                if a1.button("🔑 새 비번 발급", key="admin_reset_pw", width="stretch"):
                    try:
                        new_pw = store.reset_password(sel_id)
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"비번을 발급하지 못했습니다: {exc}")
                    else:
                        st.session_state["admin_flash_pw"] = {"id": sel_id, "name": s.get("name", ""), "password": new_pw}
                        st.session_state.pop("admin_flash_token", None)
                        st.rerun()

                confirm_tok = a2.checkbox("기존 링크를 무효화하고 새 토큰 발급", key=f"admin_confirm_tok_{sel_id}")
                if a2.button("🔗 토큰 재발급", key="admin_reset_token", width="stretch", disabled=not confirm_tok):
                    try:
                        new_token = store.reset_token(sel_id)
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"토큰을 발급하지 못했습니다: {exc}")
                    else:
                        st.session_state["admin_flash_token"] = {"id": sel_id, "token": new_token}
                        st.session_state.pop("admin_flash_pw", None)
                        st.rerun()

                if s.get("active", True):
                    if a3.button("⏸ 링크 중지", key="admin_toggle_active", width="stretch"):
                        try:
                            store.set_active(sel_id, False)
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"변경하지 못했습니다: {exc}")
                        else:
                            st.session_state.pop("admin_flash_pw", None)
                            st.rerun()
                else:
                    if a3.button("▶ 링크 다시 열기", key="admin_toggle_active", width="stretch", type="primary"):
                        try:
                            store.set_active(sel_id, True)
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"변경하지 못했습니다: {exc}")
                        else:
                            st.rerun()

    # ══════════════════════ 엑셀 일괄 업로드 ══════════════════════
    with tab_upload:
        st.markdown(
            '<div class="hint">원천 엑셀(<b>Sheet1</b> 형식: 성명·학교·대학별 등급·대학·전형·학과·합격/불합/예비번호·예비번호·최종등록)을 올리면 '
            "학생·지원 건을 명부와 맞춰 반영합니다. 학생은 <b>(학교, 이름)</b>, 지원 건은 <b>(학생, 대학, 전형, 학과)</b>로 맞춥니다. "
            "새 학생은 새 토큰·새 4자리 비번이 발급되어 <b>반영 직후 한 번만</b> 표시됩니다.</div>",
            unsafe_allow_html=True,
        )

        upload_result = st.session_state.get("admin_upload_result")
        if upload_result:
            st.success(
                f"반영 완료 — 새 학생 {len(upload_result.get('students_created', []))}명 · 새 지원 건 {upload_result.get('apps_inserted', 0)}건 · "
                f"갱신 {upload_result.get('apps_updated', 0)}건 · 그대로 {upload_result.get('unchanged', 0)}건"
            )
            created = upload_result.get("students_created") or []
            if created:
                st.warning("새 학생의 토큰·비번은 지금 한 번만 표시됩니다. 아래에서 내려받아 보관하세요.")
                disp = pd.DataFrame(
                    [{"연번": c["seq"], "학교": c["school"], "이름": c["name"], "고유토큰": c["token"], "초기비번": c["password"]} for c in created]
                )
                st.dataframe(disp, hide_index=True, width="stretch")
                try:
                    cred_csv = disp.to_csv(index=False).encode("utf-8-sig")
                    st.download_button("📥 새 학생 토큰·비번 CSV 내려받기", data=cred_csv, file_name="susi_new_students_credentials.csv", mime="text/csv", key="dl_new_cred")
                except Exception:  # noqa: BLE001
                    pass
            if st.button("결과 닫기 · 목록 새로고침", key="admin_upload_result_close"):
                st.session_state.pop("admin_upload_result", None)
                st.rerun()

        up = st.file_uploader("원천 엑셀(.xlsx) 올리기", type=["xlsx"], key="admin_upload_file")
        if up is not None:
            try:
                parsed = parsing.parse_source_workbook(up.getvalue())
            except Exception as exc:  # noqa: BLE001
                st.error(f"엑셀을 읽지 못했습니다: {exc}")
            else:
                pst = parsed.stats
                safe_name = str(up.name).replace("`", "'")[:120]
                safe_sheet = str(parsed.sheet_name).replace("`", "'")[:60]
                st.markdown(
                    f"**읽은 내용** — 파일 `{safe_name}` · 시트 `{safe_sheet}` · "
                    f"학생 **{len(parsed.students)}명** · 지원 **{len(parsed.applications)}건** · "
                    f"입력 {pst['entered']}건 · 미입력 {pst['unentered']}건 · 합격 {pst['by_status'][STATUS_PASS]} · 추합 {pst['by_status'][STATUS_EXTRA]} · "
                    f"예비 {pst['by_status'][STATUS_WAIT]} · 불합격 {pst['by_status'][STATUS_FAIL]}"
                    + ("" if parsed.has_grade else " · ⚠️ 대학별 등급 열 없음(기존 등급은 유지)")
                )

                plan_ow = importer.build_import_plan(students, applications, parsed, mode=importer.MODE_OVERWRITE)
                plan_fl = importer.build_import_plan(students, applications, parsed, mode=importer.MODE_FILL)
                s_ow = importer.plan_summary(plan_ow)
                s_fl = importer.plan_summary(plan_fl)
                preview = pd.DataFrame(
                    [
                        {"항목": "새 학생 (새 토큰·비번 발급)", "값": s_ow["new_students"]},
                        {"항목": "기존 학생과 매칭", "값": s_ow["matched_students"]},
                        {"항목": "새 지원 건 (추가)", "값": s_ow["app_inserts"]},
                        {"항목": "엑셀 값 우선 반영 시 바뀌는 건", "값": s_ow["obsolete_changes"]},
                        {"항목": "빈 칸만 채우기 시 바뀌는 건", "값": s_fl["fill_changes"]},
                        {"항목": "그대로 두는 건 (변경 없음)", "값": s_ow["unchanged"]},
                    ]
                )
                st.dataframe(preview, hide_index=True, width="stretch")
                if s_ow["warnings"]:
                    st.warning("확인 필요: " + " / ".join(str(w) for w in s_ow["warnings"][:8]) + (" …" if len(s_ow["warnings"]) > 8 else ""))

                mode_label = st.radio(
                    "반영 방식",
                    options=[MODE_LABELS[importer.MODE_OVERWRITE], MODE_LABELS[importer.MODE_FILL], MODE_LABELS[importer.MODE_PREVIEW]],
                    key="admin_upload_mode",
                )
                mode_code = next((k for k, v in MODE_LABELS.items() if v == mode_label), importer.MODE_PREVIEW)
                confirm = st.checkbox("위 내용을 확인했고 DB에 반영합니다", key="admin_upload_confirm")
                if st.button(
                    "📥 DB에 반영",
                    key="admin_upload_apply",
                    type="primary",
                    disabled=(not confirm) or mode_code == importer.MODE_PREVIEW,
                ):
                    try:
                        result = importer.apply_import(store, parsed, mode=mode_code)
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"반영하지 못했습니다: {exc}")
                    else:
                        st.session_state["admin_upload_result"] = result
                        st.rerun()
