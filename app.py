"""2027학년도 횡성인재육성관 수시 결과 입력 — Streamlit 앱.

주소
  / (공통 주소)       학생 화면 — 학교·이름·비밀번호(4자리) 본인 확인 → 본인 대학지원현황표(합격·추합·예비·불합격·최종등록 입력)
  /?t=<토큰>          학생 화면(개인 링크, 하위 호환) — 토큰 + 학교·이름·비번 3종 확인
  /?mode=admin       원장님 화면(관리자 비밀번호 → 결과표·엑셀/한글/PDF 다운로드·비번/링크 관리·엑셀 업로드)

저장소
  Streamlit Secrets 에 SUPABASE_URL · SUPABASE_SERVICE_ROLE_KEY 가 있으면 Supabase(실서버),
  없으면 data/susi_demo.sqlite (로컬 SQLite 데모)로 자동 동작한다.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import streamlit as st

import admin_view
import auth
import db
import exports
import student_view
import theme

APP_TITLE = "횡성인재 수시 결과 입력"
ROOT = Path(__file__).resolve().parent


def _secret(name: str, default: str = "") -> str:
    """st.secrets → 환경변수 순서로 읽는다(로컬 실행에서 secrets 파일이 없어도 동작)."""
    try:
        value = st.secrets.get(name)
    except Exception:  # noqa: BLE001 - secrets 파일이 없을 때
        value = None
    if value is None or value == "":
        value = os.environ.get(name, default)
    return str(value or "").strip()


def _qp_str(key: str) -> str:
    value = st.query_params.get(key)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value or "").strip()


def _store_version() -> str:
    """코드가 바뀌면 캐시된 Store 를 새로 만들게 하는 지문(핫리로드 뒤 옛 인스턴스 방지)."""
    digest = hashlib.sha1()
    for name in ("db.py", "parsing.py", "auth.py"):
        try:
            digest.update((ROOT / name).read_bytes())
        except OSError:
            pass
    return digest.hexdigest()[:10]


@st.cache_resource(show_spinner=False)
def _get_store(url: str, key: str, data_path: str, version: str) -> db.Store:
    # 주의: 인자 이름을 밑줄(_version)로 시작하면 Streamlit 캐시 키에서 빠진다 → 필수 인자로 받는다.
    return db.Store(url=url, service_key=key, data_path=data_path)


@st.cache_resource(show_spinner=False)
def _get_limiter(kind: str) -> auth.LoginLimiter:
    return auth.LoginLimiter()


def main() -> None:
    mode = _qp_str("mode").lower()
    token = _qp_str("t")
    is_admin = mode == "admin"

    st.set_page_config(
        page_title=f"{APP_TITLE} (원장님)" if is_admin else APP_TITLE,
        page_icon="🎓",
        layout="wide" if is_admin else "centered",
        initial_sidebar_state="collapsed",
    )
    theme.inject(st, admin=is_admin)

    supabase_url = _secret("SUPABASE_URL")
    supabase_key = _secret("SUPABASE_SERVICE_ROLE_KEY") or _secret("SUPABASE_KEY")
    data_path = db.resolve_data_path(ROOT)
    store = _get_store(supabase_url, supabase_key, str(data_path), _store_version())

    if is_admin:
        admin_password = _secret("ADMIN_PASSWORD")
        base_url = _secret("APP_BASE_URL") or exports.DEFAULT_BASE_URL
        admin_view.render(store, admin_password, _get_limiter("admin"), base_url)
    else:
        student_view.render(store, token, _get_limiter("student"))


if __name__ == "__main__":
    main()
