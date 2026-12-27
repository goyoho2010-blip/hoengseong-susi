"""로컬 데모용 SQLite 저장소를 **가짜 학생 데이터**로 채운다(스크린샷·개발 확인용).

  python tools/demo_seed.py --db data/susi_demo.sqlite --out data/susi_demo_credentials.json

⚠️ 여기의 이름·학교·대학·학과는 전부 지어낸 더미다. 실제 학생 데이터가 아니다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import clock  # noqa: E402
import db  # noqa: E402
import parsing  # noqa: E402

# (학교, 이름, 구분, [(등급, 대학, 전형, 학과, 결과코드, 예비번호, 최종등록)])
DEMO = [
    (
        "가람고",
        "홍길동",
        "재학생",
        [
            (2.48, "가나대", "학생부종합(농어촌)", "국문학과", "fail", "", ""),
            (2.42, "다라대", "학생부교과", "경영학과", "pass", "", "enroll"),
            (2.48, "마바대", "종합", "역사교육과", "wait", "11", ""),
            (2.48, "사아대", "교과", "수학과", "extra", "", ""),
            (2.48, "아자대", "종합", "물리학과", "", "", ""),
            (2.35, "자차대", "교과", "화학과", "", "", ""),
        ],
    ),
    (
        "가람고",
        "김하늘",
        "재학생",
        [
            (3.52, "바차대", "교과", "간호학과", "wait", "17", ""),
            (3.52, "차카대", "종합", "간호학과", "wait", "예비그룹b", ""),
            (3.52, "카타대", "교과", "의예과", "wait", "2", ""),
            (3.3, "타파대", "종합", "약학과", "", "", ""),
            (3.41, "가나대", "교과", "생명과학과", "fail", "", ""),
        ],
    ),
    (
        "가람고",
        "박서준",
        "재학생",
        [
            (1.95, "가나대", "종합", "컴퓨터공학과", "pass", "", "enroll"),
            (1.98, "다라대", "교과", "전자공학과", "pass", "", ""),
            (1.98, "마바대", "종합", "기계공학과", "extra", "3", ""),
            (2.05, "사아대", "교과", "수학과", "fail", "", ""),
        ],
    ),
    (
        "나래고",
        "이바다",
        "재학생",
        [
            (2.55, "파하대", "교과", "교육학과", "wait", "", ""),
            (2.6, "하가대", "종합", "심리학과", "fail", "", ""),
            (2.51, "가나대", "종합", "사회학과", "pass", "", ""),
            (2.58, "자차대", "교과", "경제학과", "", "", ""),
            (2.44, "카타대", "종합", "행정학과", "extra", "", ""),
        ],
    ),
    (
        "나래고",
        "최유진",
        "졸업생",
        [
            (None, "가나대", "지역균형", "ICT공과", "pass", "", "enroll"),
            (None, "다라대", "지역교과", "의예과", "wait", "3", ""),
            (None, "마바대", "지역교과", "약학과", "wait", "3", ""),
            (None, "사아대", "종합", "화학과", "fail", "", ""),
        ],
    ),
    (
        "다솜고",
        "정다운",
        "재학생",
        [
            (2.91, "가나대", "교과", "국어교육과", "pass", "", ""),
            (2.85, "타파대", "종합", "영어교육과", "wait", "6", ""),
            (2.88, "하가대", "종합", "역사교육과", "", "", ""),
        ],
    ),
]


def seed_demo(db_path: str | Path) -> list[dict]:
    path = Path(db_path)
    if path.exists():
        path.unlink()
    store = db.Store(data_path=path)
    creds: list[dict] = []
    now = clock.now_iso()
    seq = 0
    app_no = 0
    app_rows: list[dict] = []
    for school, name, cohort, apps in DEMO:
        seq += 1
        password = auth.generate_password()
        public, pw = store.create_student(seq=seq, school=school, name=name, cohort=cohort, password=password)
        creds.append(
            {
                "student_id": public["id"],
                "seq": public["seq"],
                "school": public["school"],
                "name": public["name"],
                "token": public["token"],
                "password": pw,
            }
        )
        for grade, univ, track, dept, status, wait, final in apps:
            app_no += 1
            # 몇몇 칸은 이미 학생이 입력한 것처럼 저장 시각을 넣는다
            updated = "2026-12-27T11:15:00+09:00" if (status or final) and app_no % 3 == 0 else None
            app_rows.append(
                {
                    "id": f"a{app_no:03d}",
                    "student_id": public["id"],
                    "sort_order": app_no,
                    "grade": grade,
                    "university": univ,
                    "track": track,
                    "department": dept,
                    "status": status,
                    "waitlist_no": wait,
                    "final_enroll": final,
                    "updated_at": updated,
                    "created_at": now,
                }
            )
    store.upsert_applications(app_rows)
    # 첫 학생에게는 요청 메모 예시
    store.update_request_memo("s01", "화면에 없는 대학이 하나 있어요 — 원장님 확인 부탁드립니다.")
    # 두 번째 학생은 최근 로그인 기록 예시
    store.mark_login("s02", "2026-12-27T12:30:00+09:00")
    return creds


def main() -> None:
    parser = argparse.ArgumentParser(description="데모 SQLite 저장소 만들기(가짜 데이터)")
    parser.add_argument("--db", default=str(ROOT / "data" / "susi_demo.sqlite"))
    parser.add_argument("--out", default="", help="발급한 데모 토큰·비번 JSON 저장 경로(선택)")
    args = parser.parse_args()
    creds = seed_demo(args.db)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(creds, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"db": args.db, "students": len(creds), "first": creds[0]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
