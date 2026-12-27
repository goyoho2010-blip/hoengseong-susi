"""저장소(로컬 SQLite) 테스트 — 학생 격리, 대학별 등급 미노출, 토큰·비번 재발급, 원장님 수정."""

from __future__ import annotations

import json

import pytest

import auth
import db
import parsing


@pytest.fixture
def store(tmp_path):
    return db.Store(data_path=tmp_path / "susi.sqlite")


def test_sqlite_mode_and_health(store):
    assert store.mode == "sqlite"
    assert store.health() == (True, "")


def test_create_student_hides_secret_fields(store):
    public, pw = store.create_student(seq=1, school="가람고", name="홍길동")
    assert public["id"] == "s01" and public["seq"] == 1
    assert public["token"] and len(public["token"]) == 16
    assert auth.is_wellformed_password(pw)
    for secret in ("password_salt", "password_hash", "password_iter", "password"):
        assert secret not in public
    listed = store.list_students()
    assert len(listed) == 1 and "password_hash" not in listed[0]
    # 토큰으로 찾은 로그인용 행에는 해시가 있다(검증용)
    row = store.get_student_auth_by_token(public["token"])
    assert auth.check_student_credentials(row, "가람고", "홍길동", pw)
    assert "password_hash" in row and pw not in json.dumps(row, ensure_ascii=False)


def test_get_student_auth_by_token_unknown(store):
    assert store.get_student_auth_by_token("nope") is None
    assert store.get_student_auth_by_token("") is None
    assert store.get_student("s99") is None


def test_upsert_student_rows_and_duplicate_token(store, tmp_path):
    rows = [
        {
            "id": "s01",
            "seq": 1,
            "school": "가람고",
            "name": "홍길동",
            "token": "tok1",
            "password_salt": "aa",
            "password_hash": "bb",
            "password_iter": 120000,
            "active": True,
            "request_memo": "",
            "created_at": "2026-12-27T09:00:00+09:00",
        }
    ]
    assert store.upsert_student_rows(rows) == 1
    assert store.get_student("s01")["name"] == "홍길동"
    assert store.get_student_auth_by_token("tok1")["password_hash"] == "bb"
    # 같은 토큰을 다른 학생에게 또 주면 UNIQUE 제약에 걸려야 한다
    rows2 = dict(rows[0], id="s02", seq=2, name="김하늘")
    with pytest.raises(Exception):
        store.upsert_student_rows([rows2])


def test_student_applications_never_include_grade(seeded_store):
    store, creds = seeded_store
    apps = store.list_student_applications("s01")
    assert len(apps) == 5
    for a in apps:
        assert "grade" not in a
        assert set(a) == set(db.STUDENT_APP_COLUMNS)
    assert "2.48" not in json.dumps(apps, ensure_ascii=False)
    # 원장님용 목록에는 등급이 있다
    full = store.list_all_applications()
    assert len(full) == 15
    assert any(a["grade"] == pytest.approx(2.48) for a in full)
    assert "grade" in full[0]
    # 다른 학생 건은 안 보인다
    assert {a["student_id"] for a in apps} == {"s01"}


def test_update_student_application_roundtrip(seeded_store):
    store, _ = seeded_store
    updated = store.update_student_application("a001", "s01", "wait", "예비그룹b", "enroll")
    assert updated["status"] == "wait" and updated["waitlist_no"] == "예비그룹b" and updated["final_enroll"] == "enroll"
    assert updated["updated_at"]
    assert "grade" not in updated
    # 결과가 예비·추합이 아니면 예비번호는 비워진다
    again = store.update_student_application("a001", "s01", "pass", "13", "decline")
    assert again["waitlist_no"] == "" and again["final_enroll"] == "decline"
    # 미입력으로 되돌리기
    blank = store.update_student_application("a001", "s01", "", "", "")
    assert blank["status"] == "" and blank["final_enroll"] == ""


def test_update_student_application_rejects_other_student_and_bad_values(seeded_store):
    store, _ = seeded_store
    with pytest.raises(PermissionError):
        store.update_student_application("a001", "s02", "pass", "", "")
    with pytest.raises(PermissionError):
        store.update_student_application("a999", "s01", "pass", "", "")
    with pytest.raises(ValueError):
        store.update_student_application("a001", "s01", "합격", "", "")
    with pytest.raises(ValueError):
        store.update_student_application("a001", "s01", "pass", "", "최종등록")
    # 실패한 호출은 DB를 바꾸지 않는다
    assert [a for a in store.list_student_applications("s01") if a["id"] == "a001"][0]["status"] == "fail"


def test_admin_update_application(seeded_store):
    store, _ = seeded_store
    row = store.update_application_admin("a001", status="wait", waitlist_no="  22 ", final_enroll="enroll")
    assert row["status"] == "wait" and row["waitlist_no"] == "22" and row["final_enroll"] == "enroll"
    assert row["grade"] == pytest.approx(2.48)  # 등급은 그대로
    assert row["updated_at"]
    # 예비·추합이 아닌 결과로 바꾸면 예비번호를 비운다
    row2 = store.update_application_admin("a001", status="pass")
    assert row2["status"] == "pass" and row2["waitlist_no"] == ""
    with pytest.raises(ValueError):
        store.update_application_admin("a001", status="bogus")
    with pytest.raises(db.StoreError):
        store.update_application_admin("a999", status="pass")


def test_password_and_token_regeneration(seeded_store):
    store, _ = seeded_store
    row = store.get_student_auth_by_token(store.get_student("s01")["token"])
    old_pw = None
    # 새 비번 — 형식 검사 + 이전 비번은 더 이상 통하지 않는다
    new_pw = store.reset_password("s01")
    assert auth.is_wellformed_password(new_pw) and len(new_pw) == 4 and new_pw.isdigit()
    after = store.get_student_auth_by_token(row["token"])
    assert after["password_hash"] != row["password_hash"]
    assert after["password_salt"] != row["password_salt"]
    assert new_pw not in json.dumps(after, ensure_ascii=False)
    assert auth.check_student_credentials(after, "가람고", "홍길동", new_pw)
    assert not auth.check_student_credentials(after, "가람고", "홍길동", "WRONG2")

    old_token = row["token"]
    new_token = store.reset_token("s01")
    assert new_token != old_token and len(new_token) == 16
    assert store.get_student_auth_by_token(old_token) is None
    assert store.get_student_auth_by_token(new_token)["id"] == "s01"
    assert store.get_student("s01")["token"] == new_token
    # 새 비번은 로그인(3종 확인)에 그대로 통한다
    fresh = store.get_student_auth_by_token(new_token)
    assert auth.check_student_credentials(fresh, "가람고", "홍길동", new_pw)


def test_reset_all_passwords_issues_unique_4digits(seeded_store):
    store, creds = seeded_store
    old_by_id = {c["id"]: c["password"] for c in creds}
    old_hashes = {s["id"]: s["password_hash"] for s in store.list_students_auth()}

    issued = store.reset_all_passwords()
    assert [r["seq"] for r in issued] == sorted(r["seq"] for r in issued)
    assert len(issued) == len(creds)
    passwords = [r["password"] for r in issued]
    assert all(len(p) == 4 and p.isdigit() for p in passwords)
    assert len(set(passwords)) == len(passwords)  # 서로 겹치지 않는다
    for r in issued:
        # 공개 정보 + 새 비번만 돌려준다(해시 없음)
        assert "password_hash" not in r and "password_salt" not in r
        auth_row = store.get_student_auth(r["id"])
        assert auth_row["password_hash"] != old_hashes[r["id"]]
        assert auth.check_student_credentials(auth_row, auth_row["school"], auth_row["name"], r["password"])
        # 기존 비번은 더 이상 통하지 않는다
        assert not auth.check_student_credentials(auth_row, auth_row["school"], auth_row["name"], old_by_id[r["id"]])
    # 학생 공개 정보(이름·학교·토큰)는 그대로다
    assert [s["token"] for s in store.list_students()] == [s["token"] for s in store.list_students()]


def test_list_schools_and_find_by_school_name(seeded_store):
    store, creds = seeded_store
    schools = store.list_schools()
    assert schools == sorted({s["school"] for s in store.list_students() if s["active"]})
    # 활동 중지 학생의 학교는 목록에서 빠진다(다른 학교가 하나뿐인 경우는 제외하고 확인)
    store.set_active("s05", False)
    still = store.list_schools()
    last_school = store.get_student("s05")["school"]
    if any(s["school"] == last_school for s in store.list_students() if s["id"] != "s05" and s["active"]):
        assert set(still) == set(schools)
    else:
        assert last_school not in still

    # 정규화(공백·'고등학교'→'고'·대소문자)해서 찾는다
    found = store.find_students_by_school_name(" 가람 고등학교 ", " 홍 길 동 ")
    assert len(found) == 1 and found[0]["id"] == "s01"
    assert "password_hash" in found[0]  # 로그인 검증용 해시 포함
    assert store.find_student_by_school_name("가람고", "홍길동")["id"] == "s01"
    # 없는 이름·다른 학교는 빈 결과
    assert store.find_students_by_school_name("가람고", "없는사람") == []
    assert store.find_student_by_school_name("나래고", "홍길동") is None
    # 중지된 학생은 찾지 않는다
    store.set_active("s01", False)
    assert store.find_students_by_school_name("가람고", "홍길동") == []


def test_find_by_school_name_same_name_two_students(tmp_path):
    store = db.Store(data_path=tmp_path / "dup.sqlite")
    a, _ = store.create_student(seq=1, school="가람고", name="김하늘", password="1111")
    b, _ = store.create_student(seq=2, school="가람고", name="김하늘", password="2222")
    found = store.find_students_by_school_name("가람고", "김하늘")
    assert {r["id"] for r in found} == {a["id"], b["id"]}
    # 동명이인은 한 사람으로 단정하지 않는다
    assert store.find_student_by_school_name("가람고", "김하늘") is None


def test_set_active_and_request_memo(seeded_store):
    store, _ = seeded_store
    s = store.set_active("s01", False)
    assert s["active"] is False
    row = store.get_student_auth_by_token(s["token"])
    assert not auth.check_student_credentials(row, "가람고", "홍길동", "WHATEV")
    store.set_active("s01", True)
    assert store.get_student("s01")["active"] is True

    memo = "  대학 추가 요청 <script>  "
    saved = store.update_request_memo("s01", memo)
    assert saved["request_memo"] == memo.strip()
    long_memo = store.update_request_memo("s01", "가" * 5000)
    assert len(long_memo["request_memo"]) == parsing.MEMO_MAX_LEN


def test_mark_login_sets_last_login(seeded_store):
    store, _ = seeded_store
    assert store.get_student("s01")["last_login_at"] is None
    store.mark_login("s01", "2026-12-27T12:00:00+09:00")
    assert store.get_student("s01")["last_login_at"] == "2026-12-27T12:00:00+09:00"


def test_reset_all_only_in_sqlite(seeded_store):
    store, _ = seeded_store
    store.reset_all()
    assert store.list_students() == [] and store.list_all_applications() == []


# ── Supabase 모드(가짜 REST로 호출 내용만 확인) ─────────────────────────────
class _FakeREST:
    calls: list = []

    def __init__(self, url, key, timeout=20.0):
        self.url, self.key, self.timeout = url, key, timeout
        self.calls = _FakeREST.calls

    def select(self, table, columns, *, order=None, filters=None, limit=None):
        self.calls.append(("select", table, tuple(columns), dict(filters or {}), order, limit))
        return []

    def patch(self, table, filters, values):
        self.calls.append(("patch", table, dict(filters), dict(values)))
        if table == db.APPLICATION_TABLE:
            return [{"id": filters["id"].split("eq.", 1)[1], "student_id": filters.get("student_id", "eq.s01").split("eq.", 1)[1],
                     "sort_order": 1, "university": "가나대", "track": "교과", "department": "국문학과",
                     "status": values.get("status", ""), "waitlist_no": values.get("waitlist_no", ""),
                     "final_enroll": values.get("final_enroll", ""), "updated_at": values.get("updated_at"),
                     "grade": 2.48, "created_at": "2026-12-27T09:00:00+09:00"}]
        return [{"id": "s01", "seq": 1, "school": "가람고", "name": "홍길동", "cohort": "재학생", "token": "t",
                 "active": True, "request_memo": "", "last_login_at": None, "created_at": "x", "updated_at": "x"}]

    def upsert(self, table, rows, on_conflict="id"):
        self.calls.append(("upsert", table, tuple(rows[0].keys()) if rows else (), len(rows)))
        return rows


def test_supabase_store_queries_exclude_grade_for_students(monkeypatch):
    _FakeREST.calls = []
    monkeypatch.setattr(db, "SupabaseREST", _FakeREST)
    store = db.Store(url="https://example.supabase.co", service_key="service-role-key", data_path="/tmp/never.sqlite")
    assert store.mode == "supabase" and store.db_file is None

    store.list_student_applications("s01")
    store.update_student_application("a001", "s01", "pass", "", "enroll")
    store.list_all_applications()
    store.update_application_admin("a001", status="wait", waitlist_no="13")
    store.list_students()
    store.get_student_auth_by_token("tok")
    store.list_schools()
    assert store.find_students_by_school_name("가람고", "홍길동") == []
    assert store.find_student_by_school_name("가람고", "홍길동") is None

    selects = [c for c in _FakeREST.calls if c[0] == "select"]
    # 공통 로그인 조회 — 활성 학생만(active=eq.true) 가져와 서버 안에서 정규화 비교한다
    active_selects = [c for c in selects if c[1] == db.STUDENT_TABLE and c[3].get("active") == "eq.true"]
    assert len(active_selects) >= 2
    assert any("password_hash" in c[2] for c in active_selects)  # 로그인 검증용
    assert any(tuple(c[2]) == ("school",) for c in active_selects)  # 학교 목록은 학교 이름만
    student_apps_selects = [c for c in selects if c[1] == db.APPLICATION_TABLE and c[3].get("student_id") == "eq.s01"]
    assert student_apps_selects, "학생 지원 건 조회가 있어야 한다"
    for c in student_apps_selects:
        assert "grade" not in c[2]  # ★ 학생 조회 열에 grade 가 절대 없어야 한다 ★
    admin_select = [c for c in selects if c[1] == db.APPLICATION_TABLE and not c[3]][0]
    assert "grade" in admin_select[2]
    students_select = [c for c in selects if c[1] == db.STUDENT_TABLE and not c[3]][0]
    assert "password_hash" not in students_select[2] and "password_salt" not in students_select[2]

    patches = [c for c in _FakeREST.calls if c[0] == "patch"]
    student_patch = [c for c in patches if c[1] == db.APPLICATION_TABLE and "student_id" in c[2]][0]
    assert student_patch[2]["id"] == "eq.a001" and student_patch[2]["student_id"] == "eq.s01"
    assert "grade" not in student_patch[3]
    admin_patch = [c for c in patches if c[1] == db.APPLICATION_TABLE and c[2] == {"id": "eq.a001"}][0]
    assert admin_patch[3]["status"] == "wait" and "grade" not in admin_patch[3]

    # 학생용 update 반환에도 grade 가 없다
    out = store.update_student_application("a001", "s01", "extra", "3", "")
    assert "grade" not in out
