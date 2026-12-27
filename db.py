"""저장소 — Supabase(실서버) / 로컬 SQLite(데모·시험) 같은 인터페이스.

- 실서버: 기존 학습NAVI·9to10 수파베이스 프로젝트를 그대로 쓰되, 새 테이블
  `susi_2027_students` · `susi_2027_applications` 만 만진다(기존 테이블 불변).
  앱은 서버에서만 쓰는 **service_role 키**로 PostgREST(REST)를 호출한다.
  테이블은 RLS를 켜고 anon·authenticated 정책을 두지 않으므로 anon 키로는 읽지도 쓰지도 못한다.
- 로컬: 시크릿이 없으면 `data/` 아래 SQLite 파일로 동작한다(개발·시험·데모용).

⚠️ 학생 개인 화면에 주는 지원 건(`STUDENT_APP_COLUMNS`)에는 **`grade`(대학별 등급)가 절대 없다.**
   학생 조회·수정은 오직 이 열 목록만 쓰고, 수정은 `(id, student_id)` 둘을 함께 조건으로 건다.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

import auth
import clock
import parsing
from parsing import (
    COHORT_CURRENT,
    FINAL_NONE,
    FINAL_VALUES,
    STATUS_EXTRA,
    STATUS_NONE,
    STATUS_VALUES,
    STATUS_WAIT,
)

try:  # 실서버(또는 시험의 가짜 서버)만 requests를 쓴다
    import requests
except Exception:  # pragma: no cover
    requests = None  # type: ignore[assignment]

STUDENT_TABLE = "susi_2027_students"
APPLICATION_TABLE = "susi_2027_applications"

# 원장님·내부용 학생 열(비밀번호 해시 제외)
STUDENT_PUBLIC_COLUMNS: tuple[str, ...] = (
    "id",
    "seq",
    "school",
    "name",
    "cohort",
    "token",
    "active",
    "request_memo",
    "last_login_at",
    "created_at",
    "updated_at",
)
# 로그인 검증 때만 쓰는 전체 열(절대 화면·응답으로 내보내지 않는다)
STUDENT_AUTH_COLUMNS: tuple[str, ...] = STUDENT_PUBLIC_COLUMNS + (
    "password_salt",
    "password_hash",
    "password_iter",
)
# ★ 학생 화면에 주는 지원 건 열 — grade(대학별 등급)가 없다 ★
STUDENT_APP_COLUMNS: tuple[str, ...] = (
    "id",
    "student_id",
    "sort_order",
    "university",
    "track",
    "department",
    "status",
    "waitlist_no",
    "final_enroll",
    "updated_at",
)
# 원장님용 전체 지원 건 열
APPLICATION_COLUMNS: tuple[str, ...] = STUDENT_APP_COLUMNS + ("grade", "created_at")

_STUDENT_WRITABLE = {
    "seq",
    "school",
    "name",
    "cohort",
    "token",
    "password_salt",
    "password_hash",
    "password_iter",
    "active",
    "request_memo",
    "last_login_at",
    "updated_at",
}
_APP_ADMIN_WRITABLE = {"status", "waitlist_no", "final_enroll", "updated_at"}


class StoreError(RuntimeError):
    """저장소(주로 Supabase) 오류 — 화면에 그대로 안내할 수 있는 메시지를 담는다."""


def _friendly_supabase_error(status_code: int, body: str) -> str:
    text = body or ""
    try:
        import json

        data = json.loads(text)
        code = str(data.get("code") or "")
        message = str(data.get("message") or "")
    except Exception:  # noqa: BLE001
        code, message = "", text[:300]
    if code in {"PGRST205", "42P01", "PGRST202"} or "Could not find the table" in message or "schema cache" in message:
        return "Supabase에 susi_2027_* 테이블이 아직 없습니다. supabase/001_schema.sql 을 먼저 실행해 주세요."
    if status_code in (401, 403) or code in {"42501", "PGRST301"}:
        return "Supabase 키 권한 오류입니다. Streamlit Secrets 의 SUPABASE_SERVICE_ROLE_KEY(service_role)가 맞는지 확인해 주세요."
    return f"Supabase 오류({status_code}): {message or text[:200]}"


class SupabaseREST:
    """PostgREST 호출 최소 래퍼(service_role 키)."""

    def __init__(self, url: str, key: str, timeout: float = 20.0) -> None:
        if requests is None:  # pragma: no cover
            raise StoreError("requests 패키지가 없어 Supabase에 연결할 수 없습니다.")
        self.base = url.rstrip("/") + "/rest/v1"
        self.key = key
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "apikey": key,
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
            }
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> Any:
        headers: dict[str, str] = {}
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        if prefer:
            headers["Prefer"] = prefer
        try:
            resp = self.session.request(
                method,
                f"{self.base}/{path.lstrip('/')}",
                params=params,
                json=json_body,
                headers=headers,
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001 - 네트워크 오류
            raise StoreError(f"Supabase 연결 오류: {exc}") from exc
        if resp.status_code >= 400:
            raise StoreError(_friendly_supabase_error(resp.status_code, resp.text))
        if not resp.text:
            return None
        try:
            return resp.json()
        except ValueError:
            return resp.text

    def select(self, table: str, columns: Iterable[str], *, order: str | None = None, filters: dict[str, str] | None = None, limit: int | None = None) -> list[dict]:
        params: dict[str, str] = {"select": ",".join(columns)}
        if order:
            params["order"] = order
        if limit:
            params["limit"] = str(limit)
        if filters:
            params.update(filters)
        rows = self.request("GET", table, params=params)
        return list(rows or [])

    def insert(self, table: str, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        data = self.request("POST", table, json_body=rows, prefer="return=representation")
        return list(data or [])

    def upsert(self, table: str, rows: list[dict], on_conflict: str = "id") -> list[dict]:
        if not rows:
            return []
        data = self.request(
            "POST",
            table,
            params={"on_conflict": on_conflict},
            json_body=rows,
            prefer="resolution=merge-duplicates,return=representation",
        )
        return list(data or [])

    def patch(self, table: str, filters: dict[str, str], values: dict) -> list[dict]:
        data = self.request(
            "PATCH",
            table,
            params=filters,
            json_body=values,
            prefer="return=representation",
        )
        return list(data or [])


def _public_student(row: Mapping[str, Any]) -> dict:
    out = {k: row.get(k) for k in STUDENT_PUBLIC_COLUMNS}
    out["active"] = bool(row.get("active", True))
    out["seq"] = int(row.get("seq") or 0)
    out["request_memo"] = row.get("request_memo") or ""
    return out


def _auth_student(row: Mapping[str, Any]) -> dict:
    out = _public_student(row)
    out["password_salt"] = row.get("password_salt") or ""
    out["password_hash"] = row.get("password_hash") or ""
    out["password_iter"] = int(row.get("password_iter") or auth.PBKDF2_ITERATIONS)
    return out


def _public_app(row: Mapping[str, Any]) -> dict:
    """학생에게 주는 지원 건 — 화이트리스트 열만. grade 는 어떤 경우에도 넣지 않는다."""
    return {k: row.get(k) for k in STUDENT_APP_COLUMNS}


def _full_app(row: Mapping[str, Any]) -> dict:
    out = {k: row.get(k) for k in APPLICATION_COLUMNS}
    out["sort_order"] = int(row.get("sort_order") or 0)
    out["status"] = row.get("status") or STATUS_NONE
    out["waitlist_no"] = row.get("waitlist_no") or ""
    out["final_enroll"] = row.get("final_enroll") or FINAL_NONE
    out["grade"] = row.get("grade")
    return out


class Store:
    """수시 결과 저장소. url·service_key가 둘 다 있으면 Supabase, 아니면 로컬 SQLite."""

    def __init__(self, url: str = "", service_key: str = "", data_path: str | Path = "data/susi_demo.sqlite") -> None:
        self.url = (url or "").strip()
        self.service_key = (service_key or "").strip()
        self.data_path = Path(data_path)
        if self.url and self.service_key:
            self.mode = "supabase"
            self.sb = SupabaseREST(self.url, self.service_key)
            self.db_file: str | None = None
        else:
            self.mode = "sqlite"
            self.sb = None
            self.db_file = str(self.data_path)
            self.data_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_sqlite()

    # ── SQLite 초기화 ──────────────────────────────────────────────────
    def _conn(self) -> sqlite3.Connection:
        assert self.db_file
        conn = sqlite3.connect(self.db_file, timeout=20)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_sqlite(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS susi_2027_students (
                  id TEXT PRIMARY KEY,
                  seq INTEGER NOT NULL,
                  school TEXT NOT NULL,
                  name TEXT NOT NULL,
                  cohort TEXT NOT NULL DEFAULT '재학생',
                  token TEXT NOT NULL UNIQUE,
                  password_salt TEXT NOT NULL,
                  password_hash TEXT NOT NULL,
                  password_iter INTEGER NOT NULL DEFAULT 120000,
                  active INTEGER NOT NULL DEFAULT 1,
                  request_memo TEXT NOT NULL DEFAULT '',
                  last_login_at TEXT,
                  created_at TEXT NOT NULL,
                  updated_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS susi_2027_applications (
                  id TEXT PRIMARY KEY,
                  student_id TEXT NOT NULL REFERENCES susi_2027_students(id) ON DELETE CASCADE,
                  sort_order INTEGER NOT NULL DEFAULT 0,
                  grade REAL,
                  university TEXT NOT NULL,
                  track TEXT NOT NULL DEFAULT '',
                  department TEXT NOT NULL DEFAULT '',
                  status TEXT NOT NULL DEFAULT '' CHECK (status IN ('', 'pass', 'extra', 'wait', 'fail')),
                  waitlist_no TEXT NOT NULL DEFAULT '',
                  final_enroll TEXT NOT NULL DEFAULT '' CHECK (final_enroll IN ('', 'enroll', 'decline')),
                  updated_at TEXT,
                  created_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_susi_2027_apps_student ON susi_2027_applications(student_id, sort_order)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_susi_2027_students_token ON susi_2027_students(token)")

    # ── 상태 확인 ──────────────────────────────────────────────────────
    def health(self) -> tuple[bool, str]:
        """테이블에 닿는지 확인. (ok, 안내문)"""
        try:
            if self.mode == "supabase":
                self.sb.select(STUDENT_TABLE, ["id"], limit=1)
            else:
                with self._conn() as conn:
                    conn.execute("SELECT id FROM susi_2027_students LIMIT 1").fetchall()
            return True, ""
        except StoreError as exc:
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001
            return False, f"저장소 오류: {exc}"

    # ── 학생: 읽기 ─────────────────────────────────────────────────────
    def list_students(self) -> list[dict]:
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, STUDENT_PUBLIC_COLUMNS, order="seq.asc,id.asc")
            return [_public_student(r) for r in rows]
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(STUDENT_PUBLIC_COLUMNS)} FROM susi_2027_students ORDER BY seq ASC, id ASC"
            ).fetchall()
        return [_public_student(dict(r)) for r in rows]

    def list_students_auth(self) -> list[dict]:
        """내부용(시험·점검): 비밀번호 해시까지 포함한 학생 전부."""
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, STUDENT_AUTH_COLUMNS, order="seq.asc,id.asc")
            return [_auth_student(r) for r in rows]
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(STUDENT_AUTH_COLUMNS)} FROM susi_2027_students ORDER BY seq ASC, id ASC"
            ).fetchall()
        return [_auth_student(dict(r)) for r in rows]

    def get_student(self, student_id: str) -> dict | None:
        if not student_id:
            return None
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, STUDENT_PUBLIC_COLUMNS, filters={"id": f"eq.{student_id}"}, limit=1)
            return _public_student(rows[0]) if rows else None
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT {', '.join(STUDENT_PUBLIC_COLUMNS)} FROM susi_2027_students WHERE id = ?", (student_id,)
            ).fetchone()
        return _public_student(dict(row)) if row else None

    def get_student_auth_by_token(self, token: str) -> dict | None:
        """개인 링크 토큰으로 학생 1명(해시 포함)을 찾는다. 없으면 None."""
        token = (token or "").strip()
        if not token:
            return None
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, STUDENT_AUTH_COLUMNS, filters={"token": f"eq.{token}"}, limit=1)
            return _auth_student(rows[0]) if rows else None
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT {', '.join(STUDENT_AUTH_COLUMNS)} FROM susi_2027_students WHERE token = ?", (token,)
            ).fetchone()
        return _auth_student(dict(row)) if row else None

    def list_schools(self) -> list[str]:
        """로그인 화면 학교 드롭다운용 — 활성 학생이 다니는 학교 이름만(이름 등은 내보내지 않는다)."""
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, ["school"], filters={"active": "eq.true"})
            names = {str(r.get("school") or "").strip() for r in rows}
        else:
            with self._conn() as conn:
                rows = conn.execute("SELECT DISTINCT school FROM susi_2027_students WHERE active = 1").fetchall()
            names = {str(r["school"] or "").strip() for r in rows}
        names.discard("")
        return sorted(names)

    def _active_students_auth(self) -> list[dict]:
        """활성 학생 전원의 로그인 검증용 행(해시 포함). 서버 내부에서만 쓰고 화면에 내보내지 않는다."""
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, STUDENT_AUTH_COLUMNS, filters={"active": "eq.true"})
            return [_auth_student(r) for r in rows]
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(STUDENT_AUTH_COLUMNS)} FROM susi_2027_students WHERE active = 1 ORDER BY seq ASC, id ASC"
            ).fetchall()
        return [_auth_student(dict(r)) for r in rows]

    def find_students_by_school_name(self, school: Any, name: Any) -> list[dict]:
        """공통 주소 로그인용 — 학교·이름이 맞는 **활성** 학생 전부(해시 포함). 없으면 [].

        공백·대소문자·'고등학교/고' 표기 차이는 auth.normalize_* 로 맞춘다.
        동명이인(같은 학교·이름 2명 이상)이면 둘 다 돌려주고, 비밀번호까지 맞는 한 명만 통과시킨다.
        """
        want_school = auth.normalize_school(school)
        want_name = auth.normalize_name(name)
        if not want_school or not want_name:
            return []
        return [
            row
            for row in self._active_students_auth()
            if auth.normalize_school(row.get("school")) == want_school
            and auth.normalize_name(row.get("name")) == want_name
        ]

    def find_student_by_school_name(self, school: Any, name: Any) -> dict | None:
        """위 결과가 정확히 1명일 때만 그 학생(해시 포함). 0명이거나 동명이인이면 None."""
        matches = self.find_students_by_school_name(school, name)
        return matches[0] if len(matches) == 1 else None

    def get_student_auth(self, student_id: str) -> dict | None:
        if not student_id:
            return None
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, STUDENT_AUTH_COLUMNS, filters={"id": f"eq.{student_id}"}, limit=1)
            return _auth_student(rows[0]) if rows else None
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT {', '.join(STUDENT_AUTH_COLUMNS)} FROM susi_2027_students WHERE id = ?", (student_id,)
            ).fetchone()
        return _auth_student(dict(row)) if row else None

    # ── 학생: 쓰기 ─────────────────────────────────────────────────────
    def _student_update(self, student_id: str, values: dict[str, Any]) -> dict | None:
        clean = {k: v for k, v in values.items() if k in _STUDENT_WRITABLE}
        if not clean:
            raise ValueError("수정할 항목이 없습니다.")
        clean["updated_at"] = clock.now_iso()
        if self.mode == "supabase":
            rows = self.sb.patch(STUDENT_TABLE, {"id": f"eq.{student_id}"}, clean)
            return _public_student(rows[0]) if rows else None
        if "active" in clean:
            clean["active"] = 1 if clean["active"] else 0
        sets = ", ".join(f"{k} = ?" for k in clean)
        with self._conn() as conn:
            cur = conn.execute(f"UPDATE susi_2027_students SET {sets} WHERE id = ?", (*clean.values(), student_id))
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                f"SELECT {', '.join(STUDENT_PUBLIC_COLUMNS)} FROM susi_2027_students WHERE id = ?", (student_id,)
            ).fetchone()
        return _public_student(dict(row)) if row else None

    def mark_login(self, student_id: str, when: str | None = None) -> None:
        try:
            self._student_update(student_id, {"last_login_at": when or clock.now_iso()})
        except Exception:  # noqa: BLE001 - 접속 기록 실패가 로그인을 막지 않게
            pass

    def update_request_memo(self, student_id: str, memo: Any) -> dict:
        text = str(memo or "").strip()[: parsing.MEMO_MAX_LEN]
        row = self._student_update(student_id, {"request_memo": text})
        if not row:
            raise StoreError("학생 정보를 찾을 수 없습니다.")
        return row

    def set_active(self, student_id: str, active: bool) -> dict:
        row = self._student_update(student_id, {"active": bool(active)})
        if not row:
            raise StoreError("학생 정보를 찾을 수 없습니다.")
        return row

    def list_tokens(self) -> set[str]:
        if self.mode == "supabase":
            rows = self.sb.select(STUDENT_TABLE, ["token"])
            return {str(r.get("token") or "") for r in rows}
        with self._conn() as conn:
            rows = conn.execute("SELECT token FROM susi_2027_students").fetchall()
        return {str(r["token"]) for r in rows}

    def _new_token(self) -> str:
        used = self.list_tokens()
        for _ in range(20):
            t = auth.generate_token()
            if t not in used:
                return t
        raise StoreError("토큰을 새로 만들지 못했습니다. 다시 시도해 주세요.")

    def reset_token(self, student_id: str) -> str:
        token = self._new_token()
        row = self._student_update(student_id, {"token": token})
        if not row:
            raise StoreError("학생 정보를 찾을 수 없습니다.")
        return token

    def reset_password(self, student_id: str) -> str:
        """새 4자리 숫자 비번을 만들어 해시만 저장하고, 원문을 한 번 돌려준다(화면에 1회 표시용)."""
        password = auth.generate_password()
        salt_hex, hash_hex, iterations = auth.hash_password(password)
        row = self._student_update(
            student_id,
            {"password_salt": salt_hex, "password_hash": hash_hex, "password_iter": iterations},
        )
        if not row:
            raise StoreError("학생 정보를 찾을 수 없습니다.")
        return password

    def reset_all_passwords(self) -> list[dict]:
        """전체 학생의 비번을 4자리 숫자로 일괄 재발급한다(학생끼리 겹치지 않게).

        DB에는 해시만 저장하고, 원문은 이 호출의 반환값(화면 1회 표시·배포용 엑셀)에만 담는다.
        돌려주는 각 항목: 공개 학생 정보 + 'password' (원문).
        """
        students = sorted(self.list_students(), key=lambda s: int(s.get("seq") or 0))
        if not students:
            raise StoreError("등록된 학생이 없습니다.")
        used: set[str] = set()
        issued: list[dict] = []
        for s in students:
            password = ""
            for _ in range(200):
                candidate = auth.generate_password()
                if candidate not in used:
                    password = candidate
                    break
            if not password:
                raise StoreError("겹치지 않는 새 비밀번호를 만들지 못했습니다. 다시 시도해 주세요.")
            used.add(password)
            salt_hex, hash_hex, iterations = auth.hash_password(password)
            row = self._student_update(
                s["id"],
                {"password_salt": salt_hex, "password_hash": hash_hex, "password_iter": iterations},
            )
            if not row:
                raise StoreError("학생 정보를 찾을 수 없습니다.")
            item = dict(s)
            item["password"] = password
            issued.append(item)
        return issued

    def create_student(
        self,
        *,
        seq: int,
        school: str,
        name: str,
        cohort: str = COHORT_CURRENT,
        student_id: str | None = None,
        token: str | None = None,
        password: str | None = None,
        active: bool = True,
        request_memo: str = "",
    ) -> tuple[dict, str]:
        """새 학생 1명 추가 → (공개 정보, 발급한 비밀번호)."""
        sid = student_id or (f"s{seq:02d}" if seq < 100 else f"s{seq:03d}")
        used_ids = {s["id"] for s in self.list_students()}
        while sid in used_ids:
            sid += "x"
        tok = token or self._new_token()
        pw = password or auth.generate_password()
        salt_hex, hash_hex, iterations = auth.hash_password(pw)
        now = clock.now_iso()
        row = {
            "id": sid,
            "seq": int(seq),
            "school": str(school).strip(),
            "name": str(name).strip(),
            "cohort": cohort or COHORT_CURRENT,
            "token": tok,
            "password_salt": salt_hex,
            "password_hash": hash_hex,
            "password_iter": iterations,
            "active": bool(active),
            "request_memo": str(request_memo or "")[: parsing.MEMO_MAX_LEN],
            "last_login_at": None,
            "created_at": now,
            "updated_at": now,
        }
        if self.mode == "supabase":
            self.sb.upsert(STUDENT_TABLE, [row])
        else:
            cols = list(STUDENT_PUBLIC_COLUMNS) + ["password_salt", "password_hash", "password_iter"]
            marks = ", ".join("?" for _ in cols)
            vals = [1 if row.get(k) is True else (0 if row.get(k) is False else row.get(k)) for k in cols]
            updates = ", ".join(f"{k} = excluded.{k}" for k in cols if k != "id")
            with self._conn() as conn:
                conn.execute(
                    f"INSERT INTO susi_2027_students ({', '.join(cols)}) VALUES ({marks}) "
                    f"ON CONFLICT(id) DO UPDATE SET {updates}",
                    vals,
                )
        return _public_student(row), pw

    def upsert_student_rows(self, rows: Iterable[Mapping[str, Any]]) -> int:
        """학생 행 일괄 upsert(시드·시험용, 해시 포함 행 그대로)."""
        clean: list[dict] = []
        for r in rows:
            row = {k: r.get(k) for k in _STUDENT_WRITABLE}
            row["id"] = r["id"]
            row["cohort"] = row.get("cohort") or COHORT_CURRENT
            row["active"] = bool(row.get("active", True))
            row["request_memo"] = row.get("request_memo") or ""
            row["password_iter"] = int(row.get("password_iter") or auth.PBKDF2_ITERATIONS)
            row["created_at"] = r.get("created_at") or clock.now_iso()
            row["updated_at"] = r.get("updated_at") or row["created_at"]
            clean.append(row)
        if not clean:
            return 0
        if self.mode == "supabase":
            self.sb.upsert(STUDENT_TABLE, clean)
            return len(clean)
        cols = list(STUDENT_PUBLIC_COLUMNS) + ["password_salt", "password_hash", "password_iter"]
        updates = ", ".join(f"{k} = excluded.{k}" for k in cols if k != "id")
        with self._conn() as conn:
            for row in clean:
                vals = [1 if row.get(k) is True else (0 if row.get(k) is False else row.get(k)) for k in cols]
                marks = ", ".join("?" for _ in cols)
                conn.execute(
                    f"INSERT INTO susi_2027_students ({', '.join(cols)}) VALUES ({marks}) "
                    f"ON CONFLICT(id) DO UPDATE SET {updates}",
                    vals,
                )
        return len(clean)

    # ── 지원 건: 학생 화면용(등급 없음!) ──────────────────────────────
    def list_student_applications(self, student_id: str) -> list[dict]:
        """학생 본인 화면용 — STUDENT_APP_COLUMNS 만. grade 는 조회 자체를 하지 않는다."""
        if not student_id:
            return []
        if self.mode == "supabase":
            rows = self.sb.select(
                APPLICATION_TABLE,
                STUDENT_APP_COLUMNS,
                filters={"student_id": f"eq.{student_id}"},
                order="sort_order.asc,id.asc",
            )
        else:
            with self._conn() as conn:
                rows = conn.execute(
                    f"SELECT {', '.join(STUDENT_APP_COLUMNS)} FROM susi_2027_applications "
                    "WHERE student_id = ? ORDER BY sort_order ASC, id ASC",
                    (student_id,),
                ).fetchall()
            rows = [dict(r) for r in rows]
        return [_public_app(r) for r in rows]

    def update_student_application(
        self,
        app_id: str,
        student_id: str,
        status: str,
        waitlist_no: Any = "",
        final_enroll: str = "",
    ) -> dict:
        """학생이 자기 지원 건 1개를 저장한다. (id, student_id)가 둘 다 맞아야 한다."""
        if not parsing.is_valid_status(status):
            raise ValueError("결과 값이 올바르지 않습니다.")
        if not parsing.is_valid_final(final_enroll):
            raise ValueError("최종등록 값이 올바르지 않습니다.")
        wait = parsing.clean_waitlist(waitlist_no)
        if status not in (STATUS_WAIT, STATUS_EXTRA):
            wait = ""
        values = {
            "status": status,
            "waitlist_no": wait,
            "final_enroll": final_enroll,
            "updated_at": clock.now_iso(),
        }
        if self.mode == "supabase":
            # select 없이 update 한 뒤 반환된 행에서 학생용 열만 골라 돌려준다
            rows = self.sb.patch(
                APPLICATION_TABLE,
                {"id": f"eq.{app_id}", "student_id": f"eq.{student_id}"},
                values,
            )
            if not rows:
                raise PermissionError("본인 지원 건이 아니거나 찾을 수 없습니다.")
            return _public_app(rows[0])
        sets = ", ".join(f"{k} = ?" for k in values)
        with self._conn() as conn:
            cur = conn.execute(
                f"UPDATE susi_2027_applications SET {sets} WHERE id = ? AND student_id = ?",
                (*values.values(), app_id, student_id),
            )
            if cur.rowcount == 0:
                raise PermissionError("본인 지원 건이 아니거나 찾을 수 없습니다.")
            row = conn.execute(
                f"SELECT {', '.join(STUDENT_APP_COLUMNS)} FROM susi_2027_applications WHERE id = ? AND student_id = ?",
                (app_id, student_id),
            ).fetchone()
        return _public_app(dict(row))

    # ── 지원 건: 원장님·내보내기용(등급 포함) ─────────────────────────
    def list_all_applications(self) -> list[dict]:
        if self.mode == "supabase":
            rows = self.sb.select(APPLICATION_TABLE, APPLICATION_COLUMNS, order="sort_order.asc,id.asc")
        else:
            with self._conn() as conn:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        f"SELECT {', '.join(APPLICATION_COLUMNS)} FROM susi_2027_applications ORDER BY sort_order ASC, id ASC"
                    ).fetchall()
                ]
        return [_full_app(r) for r in rows]

    def update_application_admin(
        self,
        app_id: str,
        *,
        status: str | None = None,
        waitlist_no: Any = None,
        final_enroll: str | None = None,
    ) -> dict:
        values: dict[str, Any] = {}
        if status is not None:
            if not parsing.is_valid_status(status):
                raise ValueError("결과 값이 올바르지 않습니다.")
            values["status"] = status
        if final_enroll is not None:
            if not parsing.is_valid_final(final_enroll):
                raise ValueError("최종등록 값이 올바르지 않습니다.")
            values["final_enroll"] = final_enroll
        if waitlist_no is not None:
            values["waitlist_no"] = parsing.clean_waitlist(waitlist_no)
        if not values:
            raise ValueError("수정할 항목이 없습니다.")
        if values.get("status") in STATUS_VALUES and values.get("status") not in (STATUS_WAIT, STATUS_EXTRA) and "waitlist_no" not in values:
            values["waitlist_no"] = ""
        values["updated_at"] = clock.now_iso()
        if self.mode == "supabase":
            rows = self.sb.patch(APPLICATION_TABLE, {"id": f"eq.{app_id}"}, values)
            if not rows:
                raise StoreError("지원 건을 찾을 수 없습니다.")
            return _full_app(rows[0])
        sets = ", ".join(f"{k} = ?" for k in values)
        with self._conn() as conn:
            cur = conn.execute(f"UPDATE susi_2027_applications SET {sets} WHERE id = ?", (*values.values(), app_id))
            if cur.rowcount == 0:
                raise StoreError("지원 건을 찾을 수 없습니다.")
            row = conn.execute(f"SELECT {', '.join(APPLICATION_COLUMNS)} FROM susi_2027_applications WHERE id = ?", (app_id,)).fetchone()
        return _full_app(dict(row))

    def upsert_applications(self, rows: Iterable[Mapping[str, Any]]) -> int:
        """지원 건 일괄 upsert(시드·업로드). 없는 칸은 안전한 기본값으로 채운다."""
        clean: list[dict] = []
        now = clock.now_iso()
        for r in rows:
            status = r.get("status") if parsing.is_valid_status(r.get("status")) else STATUS_NONE
            final = r.get("final_enroll") if parsing.is_valid_final(r.get("final_enroll")) else FINAL_NONE
            wait = parsing.clean_waitlist(r.get("waitlist_no")) if status in (STATUS_WAIT, STATUS_EXTRA) else ""
            grade = r.get("grade")
            try:
                grade = float(grade) if grade not in (None, "") else None
            except (TypeError, ValueError):
                grade = None
            clean.append(
                {
                    "id": str(r["id"]),
                    "student_id": str(r["student_id"]),
                    "sort_order": int(r.get("sort_order") or 0),
                    "grade": grade,
                    "university": str(r.get("university") or "").strip(),
                    "track": str(r.get("track") or "").strip(),
                    "department": str(r.get("department") or "").strip(),
                    "status": status,
                    "waitlist_no": wait,
                    "final_enroll": final,
                    "updated_at": r.get("updated_at"),
                    "created_at": r.get("created_at") or now,
                }
            )
        if not clean:
            return 0
        if self.mode == "supabase":
            self.sb.upsert(APPLICATION_TABLE, clean)
            return len(clean)
        cols = list(APPLICATION_COLUMNS)
        updates = ", ".join(f"{k} = excluded.{k}" for k in cols if k != "id")
        with self._conn() as conn:
            for row in clean:
                vals = [row.get(k) for k in cols]
                marks = ", ".join("?" for _ in cols)
                conn.execute(
                    f"INSERT INTO susi_2027_applications ({', '.join(cols)}) VALUES ({marks}) "
                    f"ON CONFLICT(id) DO UPDATE SET {updates}",
                    vals,
                )
        return len(clean)

    # ── 시험·점검용 ────────────────────────────────────────────────────
    def reset_all(self) -> None:
        """로컬 SQLite 데모 데이터를 비운다(Supabase에서는 금지)."""
        if self.mode != "sqlite":
            raise StoreError("실서버 저장소는 비울 수 없습니다.")
        with self._conn() as conn:
            conn.execute("DELETE FROM susi_2027_applications")
            conn.execute("DELETE FROM susi_2027_students")


def resolve_data_path(base_dir: str | Path | None = None, env_var: str = "SUSI_DATA_PATH") -> Path:
    """로컬 SQLite 파일 경로 — 환경변수 SUSI_DATA_PATH → 기본 data/susi_demo.sqlite."""
    env = os.environ.get(env_var)
    if env:
        return Path(env)
    root = Path(base_dir) if base_dir else Path.cwd()
    return root / "data" / "susi_demo.sqlite"
