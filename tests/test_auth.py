"""인증 도구 테스트 — 비밀번호 해시, 토큰, 3종 확인, 시도 제한."""

from __future__ import annotations

import re

import pytest

import auth


def test_generate_password_rules():
    for _ in range(50):
        pw = auth.generate_password()
        assert len(pw) == auth.PASSWORD_LENGTH == 4
        assert all(ch in auth.PASSWORD_DIGITS for ch in pw)
        assert re.fullmatch(r"\d{4}", pw)
        assert auth.is_wellformed_password(pw)


def test_generate_password_leading_zero_and_length():
    # 앞자리 0 도 그대로 유지되는 문자열 비번
    assert auth.generate_password(rng=lambda seq: seq[0]) == "0000"
    pw6 = auth.generate_password(length=6)
    assert len(pw6) == 6 and pw6.isdigit()


def test_password_alphabet_and_legacy_compat():
    assert auth.PASSWORD_DIGITS == "0123456789"
    # 예전 6자리 비번(하위 호환) — 혼동 문자 O·0·I·1 제외 32가지
    legacy = auth.LEGACY_PASSWORD_ALPHABET
    assert "O" not in legacy and "I" not in legacy
    assert "0" not in legacy and "1" not in legacy
    assert len(legacy) == 32
    assert auth.PASSWORD_ALPHABET == legacy
    # 새 4자리·예전 6자리 모두 형식상 받아 준다
    assert auth.is_wellformed_password("0421") is True
    assert auth.is_wellformed_password("AB23CD") is True
    assert auth.is_wellformed_password("421") is False
    assert auth.is_wellformed_password("12ab") is False
    assert auth.is_wellformed_password("123456") is False
    assert auth.is_wellformed_password(None) is False


def test_verify_password_accepts_four_digits_and_legacy_six():
    salt, digest, iters = auth.hash_password("0421")
    assert auth.verify_password("0421", salt, digest, iters) is True
    assert auth.verify_password(" 0421 ", salt, digest, iters) is True
    assert auth.verify_password("0422", salt, digest, iters) is False
    # 예전 6자리 영숫자 해시도 그대로 통한다(내부에 길이 검사를 두지 않는다)
    salt6, digest6, iters6 = auth.hash_password("AB23CD")
    assert auth.verify_password("ab23cd", salt6, digest6, iters6) is True
    assert auth.is_wellformed_password("AB23CD") is True


def test_generate_token_format_and_uniqueness():
    tokens = {auth.generate_token() for _ in range(200)}
    assert len(tokens) == 200
    assert all(re.fullmatch(r"[0-9a-f]{16}", t) for t in tokens)


def test_hash_and_verify_password():
    pw = "AB23CD"
    salt, digest, iters = auth.hash_password(pw)
    assert len(salt) == 32 and len(digest) == 64 and iters == auth.PBKDF2_ITERATIONS
    assert pw not in digest and pw not in salt
    assert auth.verify_password(pw, salt, digest, iters) is True
    assert auth.verify_password("AB23CE", salt, digest, iters) is False
    assert auth.verify_password("", salt, digest, iters) is False
    # 소문자·공백·줄바꿈 입력도 같은 비번으로 본다(휴대폰 자동 대문자 대비)
    assert auth.verify_password(" ab23cd ", salt, digest, iters) is True
    assert auth.verify_password("AB\n23CD", salt, digest, iters) is True
    # 솔트가 다르면 같은 비번이어도 해시가 다르다
    salt2, digest2, _ = auth.hash_password(pw)
    assert digest2 != digest
    assert auth.verify_password(pw, salt, digest2, iters) is False


def test_verify_password_bad_inputs():
    assert auth.verify_password("ABC", "nothex", "alsobad", 100000) is False
    assert auth.verify_password("ABC", "", "", 0) is False
    assert auth.verify_password("ABC", "00" * 16, "00" * 32, 1) is False


def test_normalize_name_and_school():
    assert auth.normalize_name(" 홍 길동 ") == "홍길동"
    assert auth.normalize_school("가람 고등학교") == auth.normalize_school("가람고")
    assert auth.normalize_school("나래여자고등학교") == auth.normalize_school("나래여고")
    assert auth.normalize_school("가람고") != auth.normalize_school("나래고")


def _student(password="AB23CD", **over):
    salt, digest, iters = auth.hash_password(password)
    row = {
        "id": "s01",
        "school": "가람고",
        "name": "홍길동",
        "active": True,
        "password_salt": salt,
        "password_hash": digest,
        "password_iter": iters,
    }
    row.update(over)
    return row


def test_check_student_credentials_three_checks():
    s = _student()
    assert auth.check_student_credentials(s, "가람고", "홍길동", "AB23CD") is True
    assert auth.check_student_credentials(s, "가람고등학교", " 홍 길동 ", "ab23cd") is True
    assert auth.check_student_credentials(s, "나래고", "홍길동", "AB23CD") is False
    assert auth.check_student_credentials(s, "가람고", "김하늘", "AB23CD") is False
    assert auth.check_student_credentials(s, "가람고", "홍길동", "WRONG2") is False
    assert auth.check_student_credentials(None, "가람고", "홍길동", "AB23CD") is False
    assert auth.check_student_credentials(_student(active=False), "가람고", "홍길동", "AB23CD") is False


def test_admin_password_matches_fail_closed():
    assert auth.admin_password_matches("secret", "secret") is True
    assert auth.admin_password_matches("secret", "Secret") is False
    assert auth.admin_password_matches("", "") is False
    assert auth.admin_password_matches(None, "x") is False
    assert auth.admin_password_matches("   ", "   ") is False
    assert auth.admin_password_matches("secret", None) is False


def test_login_limiter_lock_and_unlock():
    now = [1000.0]
    lim = auth.LoginLimiter(max_fails=5, window_seconds=900, lock_seconds=900, clock=lambda: now[0])
    key = "stu:abc"
    assert lim.locked_seconds(key) == 0
    assert lim.remaining_attempts(key) == 5
    for i in range(4):
        assert lim.register_failure(key) == 4 - i
        assert lim.locked_seconds(key) == 0
    assert lim.register_failure(key) == 0  # 5번째 → 잠금
    assert lim.locked_seconds(key) > 0
    assert lim.locked_seconds(key) == 900
    # 잠금 중에는 다른 키에 영향 없음
    assert lim.locked_seconds("stu:other") == 0
    assert lim.remaining_attempts(key) == 0
    # 15분 뒤 풀림
    now[0] += 901
    assert lim.locked_seconds(key) == 0
    assert lim.remaining_attempts(key) == 5


def test_login_limiter_reset_and_window():
    now = [0.0]
    lim = auth.LoginLimiter(max_fails=5, window_seconds=900, lock_seconds=900, clock=lambda: now[0])
    lim.register_failure("k")
    lim.register_failure("k")
    assert lim.remaining_attempts("k") == 3
    lim.reset("k")
    assert lim.remaining_attempts("k") == 5
    # 오래 전 실패는 창(window) 밖이라 사라진다
    for _ in range(4):
        lim.register_failure("w")
    now[0] += 901
    assert lim.remaining_attempts("w") == 5
    lim.register_failure("w")
    assert lim.remaining_attempts("w") == 4
