"""Playwright 로 데모 화면 스크린샷 3장을 찍는다(더미 데이터 전용).

준비:
  1) python tools/demo_seed.py --db /tmp/susi_demo.sqlite --out /tmp/creds.json
  2) SUSI_DATA_PATH=/tmp/susi_demo.sqlite ADMIN_PASSWORD=demo-admin streamlit run app.py --server.port 8601 &
  3) python tools/shoot_demo.py --base http://localhost:8601 --creds /tmp/creds.json --out-dir /workspace/tmp

결과: susi_demo_student_login.png · susi_demo_student_form.png · susi_demo_admin.png
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def _snap(page, out_dir: Path, name: str, full_page: bool = False) -> Path:
    path = out_dir / name
    page.screenshot(path=str(path), full_page=full_page)
    print("saved", path)
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("SUSI_BASE_URL", "http://localhost:8601"))
    ap.add_argument("--creds", required=True, help="demo_seed.py 가 쓴 JSON (토큰·비번)")
    ap.add_argument("--out-dir", default="/workspace/tmp")
    ap.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD", "demo-admin"))
    ap.add_argument("--student-index", type=int, default=0)
    args = ap.parse_args()

    creds = json.loads(Path(args.creds).read_text(encoding="utf-8"))
    stu = creds[args.student_index]
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = args.base.rstrip("/")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        # ── 1) 학생 로그인 (모바일 390px) ─────────────────────────────
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="ko-KR")
        page = ctx.new_page()
        page.goto(f"{base}/?t={stu['token']}", wait_until="networkidle", timeout=60000)
        page.get_by_text("수시 결과 입력", exact=False).first.wait_for(timeout=30000)
        time.sleep(1.2)
        _snap(page, out, "susi_demo_student_login.png")

        # ── 2) 학생 입력 화면 ─────────────────────────────────────────
        page.get_by_label("학교", exact=True).fill(stu["school"])
        page.get_by_label("이름", exact=True).fill(stu["name"])
        page.get_by_label("개인 비밀번호 (6자리)", exact=True).fill(stu["password"])
        page.get_by_role("button", name="본인 확인하고 들어가기").click()
        page.get_by_text("마지막 저장", exact=False).first.wait_for(timeout=30000)
        time.sleep(1.5)
        _snap(page, out, "susi_demo_student_form.png")
        _snap(page, out, "susi_demo_student_form_full.png", full_page=True)
        body = page.inner_text("body")
        # ★ 학생 화면에 '대학별 등급' 숫자가 없어야 한다 ★
        for grade in ("2.48", "2.42", "2.35"):
            assert grade not in body, f"학생 화면에 등급({grade})이 보이면 안 됩니다"
        assert "대학별 등급" not in body
        # 예비 번호 강조 확인: 첫 카드의 '예비'를 눌러 예비번호 안내가 뜨는지
        ctx.close()

        # ── 3) 원장님 화면 (데스크톱) ─────────────────────────────────
        ctx2 = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1, locale="ko-KR")
        page2 = ctx2.new_page()
        page2.goto(f"{base}/?mode=admin", wait_until="networkidle", timeout=60000)
        page2.get_by_label("관리자 비밀번호", exact=True).fill(args.admin_password)
        page2.get_by_role("button", name="원장님 로그인").click()
        page2.get_by_text("2027학년도 수시 결과 관리", exact=False).first.wait_for(timeout=30000)
        page2.get_by_text("대학별 등급", exact=False).first.wait_for(timeout=30000)
        time.sleep(1.5)
        _snap(page2, out, "susi_demo_admin.png")
        admin_body = page2.inner_text("body")
        assert "2.48" in admin_body and "대학별 등급" in admin_body
        # 표 아래쪽(학생 요약 등)도 별도 확인용
        page2.get_by_text("학생별 요약", exact=True).first.click()
        time.sleep(1.2)
        _snap(page2, out, "susi_demo_admin_summary.png")
        ctx2.close()
        browser.close()


if __name__ == "__main__":
    main()
