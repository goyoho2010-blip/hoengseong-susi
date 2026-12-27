"""본인 확인 도구 — 개인 비밀번호 해시(PBKDF2-SHA256), 토큰, 시도 횟수 제한.

- 비밀번호는 DB에 원문으로 저장하지 않는다: 무작위 솔트 + PBKDF2-HMAC-SHA256 해시.
- 개인 비밀번호는 **숫자 4자리**로 자동 발급한다(학생·원장님이 입력·전달하기 쉽게).
  예전에 발급한 6자리 영문·숫자 비밀번호의 해시도 그대로 검증된다(하위 호환).
- 개인 링크 토큰은 추측할 수 없는 난수(hex 16자리).
  공통 주소 로그인에서는 토큰 없이 학교·이름·비밀번호만으로 본인을 찾는다.
- 학교·이름 비교는 공백 제거·대소문자 무시로 관대하게, 비교 자체는 상수 시간으로 한다.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from typing import Any, Callable, Mapping

# 기본: 숫자 4자리 (0~9, 앞자리 0 도 허용 → 문자열로 다룬다)
PASSWORD_DIGITS = "0123456789"
PASSWORD_LENGTH = 4
# 예전 6자리 비밀번호(하위 호환 검증용): 혼동 문자 O, 0, I, 1 제외 → 24글자 + 8숫자 = 32가지
LEGACY_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LEGACY_PASSWORD_LENGTH = 6
PASSWORD_ALPHABET = LEGACY_PASSWORD_ALPHABET  # 옛 이름(외부 호환)
PBKDF2_ITERATIONS = 120_000
HASH_SCHEME = "pbkdf2_sha256"
SALT_BYTES = 16
TOKEN_BYTES = 8  # token_hex → 16자리

FAILS_MAX = 5
LOCK_WINDOW_SECONDS = 15 * 60
LOCK_DURATION_SECONDS = 15 * 60


# ── 비밀번호 ──────────────────────────────────────────────────────────────
def normalize_password(value: Any) -> str:
    """사용자가 입력한 비밀번호 — 앞뒤 공백 제거, 대문자로 통일(휴대폰 자동 대문자 대비)."""
    return re.sub(r"\s+", "", str(value or "")).upper()


def generate_password(length: int = PASSWORD_LENGTH, rng: Callable[[int], Any] | None = None) -> str:
    """숫자 4자리 비밀번호(기본). length 를 주면 그 길이의 숫자 비밀번호."""
    chooser = rng or secrets.choice
    return "".join(chooser(PASSWORD_DIGITS) for _ in range(length))


def generate_token(nbytes: int = TOKEN_BYTES) -> str:
    """개인 링크용 토큰(16자리 hex)."""
    return secrets.token_hex(nbytes)


def is_wellformed_password(password: str) -> bool:
    """새 4자리 숫자 비번이거나, 예전에 발급한 6자리 영숫자 비번이면 True."""
    if not isinstance(password, str):
        return False
    if len(password) == PASSWORD_LENGTH:
        return all(ch in PASSWORD_DIGITS for ch in password)
    return len(password) == LEGACY_PASSWORD_LENGTH and all(ch in LEGACY_PASSWORD_ALPHABET for ch in password)


def hash_password(
    password: Any,
    *,
    salt: bytes | None = None,
    iterations: int = PBKDF2_ITERATIONS,
) -> tuple[str, str, int]:
    """(salt_hex, hash_hex, iterations) 반환. 비밀번호는 normalize 후 해시."""
    pw = normalize_password(password)
    salt_bytes = salt if salt is not None else secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt_bytes, int(iterations))
    return salt_bytes.hex(), digest.hex(), int(iterations)


def verify_password(password: Any, salt_hex: str, hash_hex: str, iterations: int = PBKDF2_ITERATIONS) -> bool:
    """저장된 솔트·해시와 입력 비밀번호가 같은지(상수 시간 비교)."""
    try:
        salt = bytes.fromhex(str(salt_hex))
        expected = bytes.fromhex(str(hash_hex))
        rounds = int(iterations)
    except (TypeError, ValueError):
        return False
    if not salt or not expected or rounds <= 0:
        return False
    pw = normalize_password(password)
    if not pw:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


# ── 학교·이름 정규화 ──────────────────────────────────────────────────────
def normalize_name(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def normalize_school(value: Any) -> str:
    s = re.sub(r"\s+", "", str(value or ""))
    s = s.replace("여자고등학교", "여고").replace("고등학교", "고")
    return s.casefold()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def check_student_credentials(
    student: Mapping[str, Any] | None,
    school: Any,
    name: Any,
    password: Any,
) -> bool:
    """토큰으로 찾은 학생 행(student)과 입력 3종(학교·이름·비번)이 모두 맞는가."""
    if not student:
        return False
    if not bool(student.get("active", True)):
        return False
    ok_school = _same(normalize_school(school), normalize_school(student.get("school")))
    ok_name = _same(normalize_name(name), normalize_name(student.get("name")))
    ok_pw = verify_password(
        password,
        student.get("password_salt", ""),
        student.get("password_hash", ""),
        student.get("password_iter", PBKDF2_ITERATIONS),
    )
    # 셋 다 계산한 뒤에 판정한다(어느 항목이 틀렸는지 응답 시간으로 알려 주지 않게).
    return bool(ok_school and ok_name and ok_pw)


def admin_password_matches(expected: Any, entered: Any) -> bool:
    """관리자 비밀번호 비교. 미설정이면 항상 거짓(fail-closed)."""
    key = str(expected or "")
    if not key.strip():
        return False
    return hmac.compare_digest(key.encode("utf-8"), str(entered or "").encode("utf-8"))


# ── 시도 횟수 제한 ────────────────────────────────────────────────────────
class LoginLimiter:
    """같은 키(토큰/관리자)에 최근 15분 안에 5회 실패하면 15분 잠근다(서버 프로세스 공용)."""

    def __init__(
        self,
        max_fails: int = FAILS_MAX,
        window_seconds: float = LOCK_WINDOW_SECONDS,
        lock_seconds: float = LOCK_DURATION_SECONDS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.max_fails = max_fails
        self.window_seconds = window_seconds
        self.lock_seconds = lock_seconds
        self._clock = clock or time.monotonic
        self._fails: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> None:
        recent = [t for t in self._fails.get(key, []) if now - t < self.window_seconds]
        if recent:
            self._fails[key] = recent
        else:
            self._fails.pop(key, None)

    def locked_seconds(self, key: str) -> int:
        """남은 잠금 시간(초). 잠겨 있지 않으면 0."""
        with self._lock:
            now = self._clock()
            until = self._locked_until.get(key)
            if until is None:
                return 0
            if now >= until:
                self._locked_until.pop(key, None)
                self._fails.pop(key, None)
                return 0
            return max(1, int(until - now + 0.999))

    def remaining_attempts(self, key: str) -> int:
        with self._lock:
            now = self._clock()
            until = self._locked_until.get(key)
            if until is not None:
                if now < until:
                    return 0
                self._locked_until.pop(key, None)
                self._fails.pop(key, None)
                return self.max_fails
            self._prune(key, now)
            return max(0, self.max_fails - len(self._fails.get(key, [])))

    def register_failure(self, key: str) -> int:
        """실패 1회 기록 → 남은 시도 횟수(0이면 방금 잠김)."""
        with self._lock:
            now = self._clock()
            self._prune(key, now)
            fails = self._fails.setdefault(key, [])
            fails.append(now)
            if len(fails) >= self.max_fails:
                self._locked_until[key] = now + self.lock_seconds
                self._fails.pop(key, None)
                return 0
            return self.max_fails - len(fails)

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)
            self._locked_until.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._fails.clear()
            self._locked_until.clear()
