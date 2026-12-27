"""한국 시각(KST) 기준 시각 도우미.

Streamlit Community Cloud 컨테이너는 UTC로 돌기 때문에 `datetime.now()`를 그대로 쓰면
시각이 9시간 이르게 기록된다. 모든 기록·표시 시각은 이 모듈을 거쳐 Asia/Seoul 기준으로 남긴다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:  # 표준 라이브러리 zoneinfo (tzdata가 없을 수 있어 고정 +09:00으로 폴백)
    from zoneinfo import ZoneInfo

    KST = ZoneInfo("Asia/Seoul")
except Exception:  # pragma: no cover - tzdata 없는 환경
    KST = timezone(timedelta(hours=9))

KST_FIXED = timezone(timedelta(hours=9))


def now() -> datetime:
    """한국 시각(aware)."""
    return datetime.now(timezone.utc).astimezone(KST)


def now_iso() -> str:
    """한국 시각 ISO 문자열(오프셋 포함) — '2026-12-27T13:45:12+09:00'."""
    return now().isoformat(timespec="seconds")


def parse_ts(value: object) -> datetime | None:
    """DB에 저장된 시각 문자열을 한국 시각(aware)으로 바꾼다. 못 읽으면 None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST_FIXED)
    return dt.astimezone(KST)


def fmt_short(value: object) -> str:
    """'MM-DD HH:MM' (한국 시각). 비어 있으면 빈 문자열."""
    dt = parse_ts(value)
    return dt.strftime("%m-%d %H:%M") if dt else ""


def fmt_full(value: object) -> str:
    """'YYYY-MM-DD HH:MM' (한국 시각). 비어 있으면 빈 문자열."""
    dt = parse_ts(value)
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def timestamp_slug() -> str:
    """파일 이름에 붙일 '20261227_1345'."""
    return now().strftime("%Y%m%d_%H%M")
