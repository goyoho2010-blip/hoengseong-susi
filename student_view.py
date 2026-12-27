"""학생 개인 화면 — 개인 링크(?t=토큰) + 학교·이름·개인 비번 3종 확인 → 본인 지원 건 카드 입력.

⚠️ 이 화면이 받는 지원 건은 `db.STUDENT_APP_COLUMNS` 뿐이며 **대학별 등급(grade)은 들어오지 않는다.**
   화면에 그리는 모든 동적 문자열은 html.escape 로 감싼다.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from html import escape
from typing import Any, Mapping

import streamlit as st

import auth
import clock
import parsing
from parsing import (
    FINAL_ENROLL,
    FINAL_LABELS,
    FINAL_NONE,
    FINAL_ORDER,
    STATUS_EXTRA,
    STATUS_FAIL,
    STATUS_LABELS,
    STATUS_NONE,
    STATUS_PASS,
    STATUS_WAIT,
    STUDENT_STATUS_ORDER,
)

SESSION_KEY = "susi_student_session"
FLASH_KEY = "susi_student_flash"
CARD_ERROR_KEY = "susi_student_card_error"
ADMIN_VISIBLE_KEYS = ("st_", "wl_", "fe_", "memo_", "sv_")


def _token_key(token: str) -> str:
    import hashlib

    return "stu:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:20]


@dataclass
class LoginOutcome:
    ok: bool
    student: dict | None = None
    message: str = ""
    locked_seconds: int = 0
    remaining: int | None = None


def _safe_student(row: Mapping[str, Any]) -> dict:
    """화면에 들고 다닐 학생 정보 — 비밀번호 해시는 절대 넣지 않는다."""
    return {
        "id": row.get("id"),
        "seq": int(row.get("seq") or 0),
        "school": row.get("school") or "",
        "name": row.get("name") or "",
        "cohort": row.get("cohort") or parsing.COHORT_CURRENT,
        "token": row.get("token") or "",
        "active": bool(row.get("active", True)),
        "request_memo": row.get("request_memo") or "",
    }


def attempt_login(store, token: str, school: Any, name: Any, password: Any, limiter: auth.LoginLimiter) -> LoginOutcome:
    """링크 토큰 + 학교·이름·비번 확인(시도 제한 포함)."""
    token = (token or "").strip()
    locked = limiter.locked_seconds(_token_key(token))
    if locked > 0:
        return LoginOutcome(False, message=f"연속으로 여러 번 틀려 잠시 잠겼습니다. 약 {max(1, locked // 60)}분 뒤에 다시 시도해 주세요.", locked_seconds=locked)
    if not str(school or "").strip() or not str(name or "").strip() or not str(password or "").strip():
        return LoginOutcome(False, message="학교·이름·개인 비밀번호를 모두 입력해 주세요.")

    student = store.get_student_auth_by_token(token) if token else None
    if student and auth.check_student_credentials(student, school, name, password):
        limiter.reset(_token_key(token))
        store.mark_login(student["id"])
        return LoginOutcome(True, student=_safe_student(student))

    remaining = limiter.register_failure(_token_key(token))
    if remaining <= 0:
        lock = limiter.locked_seconds(_token_key(token))
        return LoginOutcome(
            False,
            message=f"5회 연속 실패로 {max(1, lock // 60)}분 동안 잠겼습니다. 잠시 후 다시 시도해 주세요.",
            locked_seconds=lock,
            remaining=0,
        )
    return LoginOutcome(
        False,
        message=f"입력하신 학교·이름·비밀번호가 맞지 않거나 링크가 유효하지 않습니다. (남은 시도 {remaining}회)",
        remaining=remaining,
    )


def _clear_widget_state() -> None:
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(ADMIN_VISIBLE_KEYS):
            st.session_state.pop(key, None)


# ── HTML 조각(테스트 가능한 순수 함수) ───────────────────────────────────
def login_hero_html() -> str:
    return (
        '<div class="login-hero">'
        '<p class="lh-kicker">횡성인재육성관 · 2027학년도 수시</p>'
        "<h2>수시 결과 입력</h2>"
        '<p class="lh-sub">안내받은 <b>개인 링크</b>로 들어오셨습니다.<br>'
        "본인 확인을 위해 <b>학교 · 이름 · 개인 비밀번호</b>를 입력해 주세요.</p>"
        "</div>"
    )


def invalid_link_html() -> str:
    return (
        '<div class="login-hero">'
        '<p class="lh-kicker">횡성인재육성관 · 2027학년도 수시</p>'
        "<h2>개인 링크로 접속해 주세요</h2>"
        '<p class="lh-sub">이 주소만으로는 열 수 없습니다.<br>'
        "원장님이 보내 드린 <b>개인 링크(주소 전체)</b>를 눌러 들어와 주세요.</p>"
        "</div>"
    )


def student_header_html(student: Mapping[str, Any], total: int, entered: int) -> str:
    name = escape(str(student.get("name") or ""))
    school = escape(str(student.get("school") or ""))
    pct = int(round(entered * 100 / total)) if total else 0
    pct = max(0, min(100, pct))
    return (
        '<div class="hero">'
        "<div>"
        '<p class="hero-kicker">2027학년도 수시 결과 입력</p>'
        f'<h2>{name}<span class="hero-school">{school}</span></h2>'
        f'<p class="hero-sub">지원 <b>{total}건</b> 중 <b>{entered}건</b> 입력 완료 · 남은 {max(0, total - entered)}건</p>'
        f'<div class="prog"><i style="width:{pct}%"></i></div>'
        "</div>"
        "</div>"
    )


def app_card_html(app: Mapping[str, Any]) -> str:
    univ = escape(str(app.get("university") or ""))
    track = escape(str(app.get("track") or ""))
    dept = escape(str(app.get("department") or ""))
    status = app.get("status") if app.get("status") in STATUS_LABELS else STATUS_NONE
    status_label = STATUS_LABELS[status]
    wait = str(app.get("waitlist_no") or "")
    badges = f'<span class="badge badge-{status or "none"}">{escape(status_label)}</span>'
    if wait and status in (STATUS_WAIT, STATUS_EXTRA):
        badges += f'<span class="wl-chip">예비 {escape(wait)}</span>'
    updated = clock.fmt_short(app.get("updated_at"))
    meta = f"마지막 저장 {updated}" if updated else "아직 저장 전"
    return (
        '<div class="app-head">'
        '<div class="app-title-row">'
        f'<div class="app-univ">{univ}</div>'
        f'<div class="app-badges">{badges}</div>'
        "</div>"
        f'<div class="app-track">{track}</div>'
        f'<div class="app-dept">{dept}</div>'
        f'<div class="app-meta">{escape(meta)}</div>'
        "</div>"
    )


def wait_hint_html() -> str:
    return (
        '<div class="wait-hint">예비 결과를 선택했어요. 아래에 예비번호를 적어 주세요 '
        "(숫자 또는 문자 — 예: 13 · 예비그룹b). 나중에 알게 되면 다시 들어와 채울 수 있습니다.</div>"
    )


def _status_summary(apps: list[Mapping[str, Any]]) -> tuple[int, int]:
    total = len(apps)
    entered = sum(1 for a in apps if (a.get("status") or STATUS_NONE) != STATUS_NONE)
    return total, entered


# ── 로그인 화면 ───────────────────────────────────────────────────────────
def _render_login(store, token: str, limiter: auth.LoginLimiter) -> None:
    st.markdown(login_hero_html(), unsafe_allow_html=True)
    with st.form("susi_login_form", clear_on_submit=False):
        school = st.text_input("학교", placeholder="예: 가람고", key="login_school", autocomplete="organization")
        name = st.text_input("이름", placeholder="이름", key="login_name", autocomplete="name")
        pw = st.text_input("개인 비밀번호 (6자리)", type="password", placeholder="영문·숫자 6자리", key="login_pw", autocomplete="current-password")
        submitted = st.form_submit_button("본인 확인하고 들어가기", type="primary", width="stretch")
    if submitted:
        outcome = attempt_login(store, token, school, name, pw, limiter)
        if outcome.ok and outcome.student:
            st.session_state[SESSION_KEY] = {"id": outcome.student["id"], "token": token}
            _clear_widget_state()
            st.rerun()
        st.error(outcome.message or "본인 확인에 실패했습니다.")
    st.markdown(
        '<div class="hint" style="margin-top:10px">비밀번호는 원장님이 보내 드린 6자리(영문·숫자)입니다. '
        "링크가 열리지 않거나 비밀번호를 잊으셨다면 원장님께 알려 주세요.</div>",
        unsafe_allow_html=True,
    )


# ── 입력 카드 ─────────────────────────────────────────────────────────────
def _render_card(store, student_id: str, app: Mapping[str, Any]) -> None:
    aid = str(app["id"])
    db_status = app.get("status") if app.get("status") in STATUS_LABELS else STATUS_NONE
    db_wait = str(app.get("waitlist_no") or "")
    db_final = app.get("final_enroll") if app.get("final_enroll") in FINAL_LABELS else FINAL_NONE

    st_key, wl_key, fe_key = f"st_{aid}", f"wl_{aid}", f"fe_{aid}"
    if st_key not in st.session_state:
        st.session_state[st_key] = db_status
    if wl_key not in st.session_state:
        st.session_state[wl_key] = db_wait
    if fe_key not in st.session_state:
        st.session_state[fe_key] = db_final

    with st.container(border=True, key=f"card_{aid}"):
        st.markdown(app_card_html(app), unsafe_allow_html=True)

        sel = st.segmented_control(
            "결과",
            options=list(STUDENT_STATUS_ORDER),
            format_func=lambda code: STATUS_LABELS.get(code, "미입력"),
            key=st_key,
            required=True,
            width="stretch",
            wrap=True,
        )
        status_value = sel if sel in STATUS_LABELS else STATUS_NONE

        wait_value = ""
        if status_value == STATUS_WAIT:
            st.markdown(wait_hint_html(), unsafe_allow_html=True)
            wait_value = st.text_input(
                "예비번호 — 꼭 적어 주세요",
                key=wl_key,
                placeholder="예: 13 또는 예비그룹b",
                max_chars=parsing.WAITLIST_MAX_LEN,
            )
        elif status_value == STATUS_EXTRA:
            wait_value = st.text_input(
                "예비번호 (추합 순번이 있으면 적어 주세요)",
                key=wl_key,
                placeholder="예: 13 또는 예비그룹b",
                max_chars=parsing.WAITLIST_MAX_LEN,
            )
        wait_value = parsing.clean_waitlist(wait_value)

        final_sel = st.segmented_control(
            "최종등록",
            options=list(FINAL_ORDER),
            format_func=lambda code: FINAL_LABELS.get(code, "미정"),
            key=fe_key,
            required=True,
            width="stretch",
            wrap=True,
        )
        final_value = final_sel if final_sel in FINAL_VALUES_SAFE else FINAL_NONE

        dirty = (status_value != db_status) or (wait_value != db_wait) or (final_value != db_final)
        if status_value == STATUS_WAIT and not wait_value:
            st.caption("ℹ️ 예비번호가 비어 있어요. 알고 있으면 위에 적어 주세요 — 지금 저장해도 나중에 채울 수 있어요.")

        def _save_callback(
            _aid: str = aid,
            _sid: str = student_id,
            _st_key: str = st_key,
            _wl_key: str = wl_key,
            _fe_key: str = fe_key,
            _status: str = status_value,
            _wait: str = wait_value,
            _final: str = final_value,
        ) -> None:
            # 버튼 클릭 콜백 — 위젯이 다시 만들어지기 전에 실행되므로 세션 값을 안전하게 바꾼다
            try:
                saved = store.update_student_application(_aid, _sid, _status, _wait, _final)
            except Exception as exc:  # noqa: BLE001
                st.session_state[CARD_ERROR_KEY] = f"저장하지 못했습니다: {exc}"
                return
            st.session_state[_st_key] = saved.get("status") or STATUS_NONE
            st.session_state[_wl_key] = saved.get("waitlist_no") or ""
            st.session_state[_fe_key] = saved.get("final_enroll") or FINAL_NONE
            st.session_state[FLASH_KEY] = (
                f"저장했어요 — {saved.get('university', '')} · 결과 {STATUS_LABELS.get(saved.get('status') or STATUS_NONE, '미입력')}"
                + (f" (예비 {saved['waitlist_no']})" if saved.get("waitlist_no") else "")
                + f" · 최종등록 {FINAL_LABELS.get(saved.get('final_enroll') or FINAL_NONE, '미정')}"
            )

        st.button(
            "변경사항 저장" if dirty else "저장됨",
            key=f"sv_{aid}",
            type="primary" if dirty else "secondary",
            disabled=not dirty,
            width="stretch",
            on_click=_save_callback,
        )


FINAL_VALUES_SAFE = set(FINAL_ORDER)


def _render_apps(store, student: dict[str, Any], token: str) -> None:
    apps = store.list_student_applications(student["id"])
    total, entered = _status_summary(apps)

    flash = st.session_state.pop(FLASH_KEY, None)
    card_error = st.session_state.pop(CARD_ERROR_KEY, None)
    st.markdown(student_header_html(student, total, entered), unsafe_allow_html=True)
    if flash:
        st.success(f"✅ {flash}")
    if card_error:
        st.error(f"⚠️ {card_error}")

    st.markdown(
        '<div class="hint" style="margin:6px 0 4px">카드마다 <b>결과</b>와 <b>최종등록</b>을 고르고 <b>변경사항 저장</b>을 눌러 주세요. '
        "예비라면 <b>예비번호</b>도 적어 주세요. 결과가 바뀌면 같은 링크로 다시 들어와 고칠 수 있습니다.</div>",
        unsafe_allow_html=True,
    )

    if not apps:
        st.markdown('<div class="empty-note">표시할 지원 건이 없습니다. 원장님께 알려 주세요.</div>', unsafe_allow_html=True)
    for app in apps:
        _render_card(store, student["id"], app)

    # ── 지원 대학 추가·수정 요청 메모 ─────────────────────────────────
    st.markdown('<div class="section-title">지원 대학 추가·수정 요청 (선택)</div>', unsafe_allow_html=True)
    memo_key = f"memo_{student['id']}"
    if memo_key not in st.session_state:
        st.session_state[memo_key] = student.get("request_memo") or ""
    memo_now = st.text_area(
        "화면에 없는 대학·전형·학과가 있거나 이름이 다르면 여기에 적어 주세요. 원장님이 확인 후 반영합니다.",
        key=memo_key,
        height=86,
        max_chars=parsing.MEMO_MAX_LEN,
        placeholder="예: OO대 학생부교과(지역균형) 경영학과가 목록에 없어요.",
        label_visibility="collapsed",
    )
    memo_clean = str(memo_now or "").strip()
    memo_saved = (student.get("request_memo") or "").strip()
    if st.button("요청 메모 저장", key="memo_save_btn", disabled=memo_clean == memo_saved, width="stretch"):
        try:
            store.update_request_memo(student["id"], memo_clean)
        except Exception as exc:  # noqa: BLE001
            st.error(f"메모를 저장하지 못했습니다: {exc}")
        else:
            student["request_memo"] = memo_clean
            st.toast("요청 메모를 저장했어요.")
            st.rerun()

    st.markdown(
        '<div class="footnote">이 화면은 본인만 볼 수 있습니다. 다른 사람의 링크를 받았다면 로그아웃해 주세요.<br>'
        "입력한 내용은 원장님 화면의 최종 결과표에 바로 반영됩니다.</div>",
        unsafe_allow_html=True,
    )
    def _logout_callback() -> None:
        st.session_state.pop(SESSION_KEY, None)
        _clear_widget_state()

    if st.button("로그아웃", key="student_logout_btn", width="stretch", on_click=_logout_callback):
        pass


# ── 진입 ──────────────────────────────────────────────────────────────────
def render(store, token: str, limiter: auth.LoginLimiter) -> None:
    token = (token or "").strip()
    if not token:
        st.markdown(invalid_link_html(), unsafe_allow_html=True)
        return

    session = st.session_state.get(SESSION_KEY)
    if session:
        student = store.get_student(session.get("id"))
        token_ok = bool(student) and hmac.compare_digest(str(student.get("token") or ""), token)
        if not token_ok or not student.get("active", True):
            st.session_state.pop(SESSION_KEY, None)
            _clear_widget_state()
            if student and not student.get("active", True):
                st.warning("이 링크는 지금 사용이 중지되었습니다. 원장님께 문의해 주세요.")
            elif not token_ok:
                st.warning("링크가 새로 바뀌었거나 로그인이 만료되었습니다. 받은 링크로 다시 본인 확인해 주세요.")
            session = None

    if not session:
        _render_login(store, token, limiter)
        return

    student = store.get_student(session["id"])
    if not student:
        st.session_state.pop(SESSION_KEY, None)
        _render_login(store, token, limiter)
        return
    _render_apps(store, student, token)
