# 2027학년도 횡성인재육성관 수시 결과 입력 (Streamlit + Supabase)

학생은 **공통 주소(`https://26-7-susi.streamlit.app`)에서 학교·이름·비밀번호 4자리**만 입력해 본인 **대학지원현황표**를 열고
지원 대학별 합격·추합·예비·불합격과 예비번호, 최종등록을 저장하며,
원장님은 **`?mode=admin`** 에서 합쳐진 전체 결과표를 온라인·엑셀(`.xlsx`)·한글(`.hwpx`)·PDF(`.pdf`)로 확인·다운로드하는 앱입니다.

- 예전에 보낸 **개인 링크(`?t=토큰`) + 학교·이름·비번 3종 확인**도 하위 호환으로 계속 동작합니다.
- 학생 개인 화면에는 **`대학별 등급` 이 절대 나오지 않습니다**(조회 열 목록에서 아예 뺐고, 테스트가 이를 지킵니다).
- 기존 학습NAVI·9to10 수파베이스 프로젝트를 그대로 쓰되, 새 테이블 `susi_2027_students` · `susi_2027_applications` 만 만집니다.
  기존 테이블(`study_*` 등)은 건드리지 않습니다.
- **실제 학생 명단·토큰·비번은 이 저장소에 없습니다.** 시험·데모는 모두 더미(가짜) 데이터이고,
  실제 데이터가 든 시드 SQL·배포표는 로컬 `downloads/` 에만 둡니다.

---

## 화면

| 주소 | 화면 | 확인 |
|---|---|---|
| `/` (공통 주소) | 학생 화면 | **학교 드롭다운(없으면 직접 입력) · 이름 · 비밀번호 4자리** → 본인 대학지원현황표 |
| `/?t=<토큰>` | 학생 화면(개인 링크, 하위 호환) | 토큰 + 학교 · 이름 · 비밀번호 4자리 |
| `/?mode=admin` | 원장님 화면 | 관리자 비밀번호(`ADMIN_PASSWORD`) |

### 학생 화면 (공통 주소 · `?t=토큰`)
- 390px 휴대폰과 PC 모두에서 편한 카드 UI. 지원 대학마다 **결과**(`미입력` / `합격` / `불합격` / `추합` / `예비`),
  **예비번호**(문자·숫자 허용, 예: `13`, `예비그룹b` — 예비를 고르면 강조 입력칸이 열림), **최종등록**(`미정` / `최종등록` / `등록포기`)을 고르고 저장합니다.
- 바뀐 내용이 있을 때만 `변경사항 저장` 버튼이 활성화되고, 저장하면 상단에 확인 배너와 칸별 저장 시각이 갱신됩니다.
- 지원 대학 추가·수정이 필요하면 맨 아래 **요청 메모**를 남길 수 있고, 원장님 화면에 바로 보입니다.
- 공통 주소 로그인:
  - 학교 선택 칸에는 **DB에 있는 학교 이름만** 나옵니다(**학생 이름 목록은 절대 노출하지 않음**). 목록에 없으면 직접 입력할 수 있습니다.
  - 같은 학교·이름 학생이 여러 명이면 **비밀번호까지 맞는 한 명만** 통과합니다(동명이인 방지).
  - 5회 연속 실패하면 15분 잠금. 어느 항목이 틀렸는지는 알려 주지 않습니다.
  - 예전 6자리 비번(해시)도 그대로 로그인됩니다 — 원장님이 `전체 비번 4자리 일괄 재발급`을 누르면 전원 4자리로 바뀝니다.

### 원장님 화면 (`?mode=admin`)
- 상단 요약 카드: 총 학생 · 총 지원 · 입력완료(%) · 미입력 · 합격 · 추합 · 예비 · 불합격 · 최종등록(등록포기/미정)
- **📊 결과표**: 학교·상태(미입력 포함)·최종등록·검색 필터, 정렬(`원천 순서` / `합격 → 추합 → 예비 → 불합격 → 미입력` / `학교 → 이름` / `최근 수정 먼저`),
  `대학별 등급` 포함 전체 표 · **학생별 요약** · **✏️ 직접 수정**(학생을 골라 표에서 결과·예비번호·최종등록을 고치고 저장)
- **⬇️ 다운로드**: **엑셀(`.xlsx`, 시트 3장) · 한글(`.hwpx`, A4 가로) · PDF(`.pdf`, A4 가로)** 3종 — 모두 지금 DB 최신 내용
- **👥 학생·링크 관리**: 공통 주소 안내, 개인 링크 목록 다운로드(비번 없음), 학생별 **새 비번 발급(4자리, 1회 표시)** · **토큰 재발급** · 링크 중지/다시 열기,
  **🔁 전체 비번 4자리 일괄 재발급**(확인 체크 → 실행 → 4자리 비번이 담긴 **배포표 `.xlsx` 즉시 다운로드**, 서로 겹치지 않게 발급)
- **📥 엑셀 일괄 업로드**: 원천 엑셀(Sheet1 형식) → 미리보기 → 반영
  - `엑셀 값 우선 반영`(엑셀에 값이 적힌 칸만 덮어쓰기) / `빈 칸만 채우기` / `미리보기만`
  - 학생은 `(학교, 이름)`, 지원 건은 `(학생, 대학, 전형, 학과)` 로 맞춥니다. 새 학생은 새 토큰·새 4자리 비번이 발급되어 반영 직후 한 번만 표시됩니다.

---

## 저장소 · 보안 설계

### Supabase (실서버)
- `supabase/001_schema.sql` 실행 → 두 테이블 + **RLS 활성화 + anon·authenticated 정책 없음 + 테이블 권한 회수(revoke) + service_role 에만 grant**.
- 앱은 Streamlit Secrets 에만 두는 **`SUPABASE_SERVICE_ROLE_KEY`(service_role, 서버 전용)** 로 PostgREST를 호출합니다.
  → 브라우저에 노출되는 anon 키로는 테이블을 읽지도 쓰지도 못합니다.
- 비밀번호는 원문 저장 없음: **PBKDF2-HMAC-SHA256 + 학생별 무작위 솔트(16바이트) + 120,000회**, 상수 시간 비교.
- 결과 코드: `''` 미입력 · `pass` 합격 · `extra` 추합(추가 합격) · `wait` 예비 · `fail` 불합격
  최종등록 코드: `''` 미정 · `enroll` 최종등록 · `decline` 등록포기

### 학생 격리·등급 비노출
- 학생 지원 건 조회 열 목록 `db.STUDENT_APP_COLUMNS` 에는 **`grade`(대학별 등급)가 없습니다** — 조회 자체를 하지 않습니다.
- 학생 저장은 `(id, student_id)` **둘을 함께 조건**으로 걸어, 링크가 다른 학생의 건을 고칠 수 없습니다.
- 세션은 로그인한 학생 한 명에게만 묶여 있고, 원장님이 링크를 중지하면 그 즉시 로그아웃됩니다(개인 링크 세션은 토큰이 바뀌어도 로그아웃).
- 공통 주소 로그인은 **학교·이름·비밀번호가 모두 맞아야** 통과하며, 화면에 **학생 이름 목록을 내려 주지 않습니다**(학교 이름 목록만).
- 화면에 넣는 모든 동적 문자열(학생·대학·전형·학과·요청 메모)은 `html.escape` / XML escape 로 처리합니다.

### 로컬 SQLite (데모·시험)
- `SUPABASE_URL`·`SUPABASE_SERVICE_ROLE_KEY` 가 없으면 `data/susi_demo.sqlite` 로 자동 동작합니다(개발·시험·스크린샷용).
- 원장님 화면에는 "지금은 로컬 SQLite 데모 모드" 경고가 크게 뜹니다. **실서버에서는 반드시 Secrets 를 넣으세요.**

---

## 폴더 구조

```
app.py                  Streamlit 진입(/ · ?t= 학생 / ?mode=admin 원장님)
db.py                   저장소 — Supabase REST(service_role) + 로컬 SQLite 같은 인터페이스
auth.py                 PBKDF2-SHA256 해시·검증, 4자리 숫자 비번/토큰 발급, 3종 확인, 시도 제한
parsing.py              원천 엑셀 파싱(병합·반복 머리글·졸업생 구역·forward-fill), 상태 정규화, 집계
importer.py             엑셀 일괄 업로드 미리보기(build_import_plan)와 반영(apply_import)
exports.py              엑셀(.xlsx)·한글(.hwpx)·PDF(.pdf)·배포표·개인링크 목록 생성/검증
seed.py                 학생별 토큰·초기 비번 발급, Supabase 시드 SQL 생성
student_view.py         학생 화면(공통 주소 로그인 · 개인 링크 로그인 · 카드 입력)
admin_view.py           원장님 화면(다운로드 3종 · 전체 비번 4자리 일괄 재발급 등)
theme.py                공용 CSS(라이트 + 남색/금색, 시스템 글꼴만)
clock.py                한국 시각(KST) 도우미
supabase/001_schema.sql  테이블·RLS·권한 (SQL Editor에 한 번 실행)
assets/hwpx_base.hwpx    HWPX 기본 서식(한글과컴퓨터 스캐폴드, 학생 데이터 없음)
assets/NotoSansCJKkr-Regular-subset.ttf  PDF용 한글 서브셋 글꼴(SIL OFL 1.1 · assets/OFL-NotoSansCJK.txt)
.streamlit/config.toml   테마·서버 설정
requirements.txt         streamlit · pandas · openpyxl · requests · reportlab
packages.txt             Streamlit Cloud apt 패키지(fonts-nanum, fonts-noto-cjk — 글꼴 폴백)
tests/                   pytest (더미 데이터만)
tools/demo_seed.py       로컬 데모 SQLite(가짜 학생 6명) 만들기
tools/shoot_demo.py      Playwright 로 데모 화면 캡처
```

---

## 로컬 실행 (데모)

```bash
python tools/demo_seed.py --db data/susi_demo.sqlite --out data/susi_demo_credentials.json
SUSI_DATA_PATH=data/susi_demo.sqlite ADMIN_PASSWORD=원하는관리자비번 \
  streamlit run app.py
```

- 콘솔에 찍힌 데모 학생의 `password`(4자리)로 `http://localhost:8501/` → 학교·이름·비번 입력 (또는 `http://localhost:8501/?t=<토큰>`)
- 원장님은 `http://localhost:8501/?mode=admin`
- 스크린샷 재현: 서버를 띄운 상태에서
  `python tools/shoot_demo.py --base http://localhost:8501 --creds data/susi_demo_credentials.json --out-dir ../../tmp`
  (Playwright 브라우저 라이브러리가 따로 있으면 `LD_LIBRARY_PATH` 를 지정)

### 시험

```bash
python -m pytest
```

파싱·정규화, 비번 해시/검증·시도 제한(4자리 숫자·예전 6자리 호환), 공통 로그인(학교·이름 정규화·동명이인·잠금),
학생 격리(남의 건 수정 거부·`grade` 미조회), 엑셀 3시트, HWPX ZIP/XML 무결성(가능하면 `rhwp` 로 열어보기까지),
PDF 헤더·A4 가로·쪽 넘김·머리행 반복·한글 글꼴 내장(`pypdf` 가 있을 때 본문 확인),
배포표 수식·값, 시드 SQL(비번 원문 미포함), 화면 HTML 이스케이프·등급 미노출, 업로드 병합 규칙, 스키마(RLS·권한)를 더미 데이터로 검사합니다.

---

## 배포 순서 (남은 일)

1. **Supabase SQL Editor** — 기존 프로젝트에서
   - ① 이 저장소의 `supabase/001_schema.sql` 전체 실행 (테이블·RLS·권한)
   - ② 로컬 `downloads/2027_횡성인재_수시_Supabase_시드.sql` 전체 실행 (학생·지원 건 시드 — 비번은 해시만, `on conflict do nothing`)
2. **Streamlit Community Cloud** — GitHub 비공개 저장소 `hoengseong-susi` 연결, Main file `app.py`
3. **Streamlit Secrets** — 아래 항목 이름 그대로 (값은 여기에 적지 않습니다):

   | 키 | 값 |
   |---|---|
   | `SUPABASE_URL` | 기존 수파베이스 프로젝트 URL (`https://<project>.supabase.co`) |
   | `SUPABASE_SERVICE_ROLE_KEY` | Supabase → Project Settings → API 의 **service_role** 키 (server 전용, 절대 공개 금지) |
   | `ADMIN_PASSWORD` | 원장님 화면 비밀번호 (미설정이면 원장님 화면은 열리지 않음) |
   | `APP_BASE_URL` | (선택) 기본 주소. 비우면 `https://26-7-susi.streamlit.app` |

4. **배포 후 한 번만**: 원장님 화면(`?mode=admin`) → **👥 학생·링크 관리** → **🔁 전체 비번 4자리 일괄 재발급** → 확인 체크 → 실행
   → 4자리 비번이 담긴 **배포표 `.xlsx`를 바로 내려받기**. (예전 6자리 비번도 계속 로그인되므로 원할 때 언제든 한 번에 바꿀 수 있습니다.)
5. 시험 배포 후: 학생 1명이 공통 주소에서 학교·이름·4자리 비번으로 로그인·저장 → 원장님 화면 결과표·엑셀·한글·PDF 다운로드 확인.

> ⚠️ service_role 키는 RLS를 우회하는 서버 전용 키입니다. GitHub·브라우저·학생에게 절대 노출하지 말고 Streamlit Secrets 에만 넣으세요.

---

## 내보내기 형식

### 엑셀(`.xlsx`, `exports.build_results_xlsx`)
- **전체 현황** — 원천 형식 그대로 `성명 · 학교 · 대학별 등급 · 대학 · 전형 · 학과 · 합격/불합/예비번호 · 예비번호 · 최종등록` + **수정시각**
  (결과·최종등록 드롭다운, 자동 필터·틀 고정, 학생 블록 교차 음영)
- **학생별 요약** — 연번·학교·성명·구분·지원·입력완료·미입력·합격·추합·예비·불합격·최종등록·등록포기·미정·최근수정·요청메모 + 합계
- **집계** — ① 학교별·결과별 건수 ② 학교별·최종등록 현황 ③ 학교별·입력 현황

### 한글(`.hwpx`, `exports.build_results_hwpx`)
- A4 **가로** · 제목·기준 줄·표(1개) · 각주 3줄. 머리행은 페이지마다 반복(`repeatHeader`), 표 안 9pt.
- 표 열: `연번 · 성명 · 학교 · 대학별 등급 · 대학 · 전형 · 학과 · 결과 · 예비번호 · 최종등록 · 수정시각`
- 표준 라이브러리(`zipfile` + XML 문자열)만으로 만듭니다 — `assets/hwpx_base.hwpx` 의 서식을 바탕으로 `Contents/section0.xml` 을 직접 생성하고
  `mimetype` 첫 항목·무압축, ZIP/XML 무결성을 `exports.validate_hwpx()` 로 검사합니다. `rhwp` CLI 가 있으면 시험에서 실제로 열어 텍스트를 확인합니다.

### PDF(`.pdf`, `exports.build_result_pdf`)
- A4 **가로** · 제목·기준·요약 통계(학생/지원/입력완료 · 합격·추합·예비·불합격·미입력·최종등록·등록포기·미정) · 결과표 · 쪽번호.
- 표 열: `연번 · 성명 · 학교 · 대학별 등급 · 대학 · 전형 · 학과 · 결과 · 예비번호 · 최종등록` — 머리행은 페이지마다 반복(`repeatRows=1`).
- 한글 글꼴: 저장소의 **서브셋 글꼴**(`assets/NotoSansCJKkr-Regular-subset.ttf`, SIL OFL 1.1)을 PDF에 내장 → 서버에 글꼴이 없어도 한글이 깨지지 않습니다.
  없으면 시스템의 Noto Sans CJK / 나눔고딕 / 맑은 고딕을 자동 탐색(클라우드용 `packages.txt`에 `fonts-nanum`, `fonts-noto-cjk`).
- 무결성은 `exports.validate_pdf()` (헤더 `%PDF-`, `%%EOF`, 쪽 수)로 검사합니다.

---

## 원천 엑셀 상태 정규화 규칙 (`parsing.normalize_status`)

| 원천 표기 | 코드 | 예비번호 |
|---|---|---|
| `합격` | `pass` | — |
| `합격 추합` · `추합` · `추가합격` | `extra` | — |
| `N` · `불합격` | `fail` | — |
| `예비11` · `예비 17` | `wait` | `11` · `17` |
| `예비2번` | `wait` | `2` |
| `예비그룹b` | `wait` | `예비그룹b` |
| `예비` | `wait` | (빈칸) |
| 빈칸 | `''` 미입력 | — |
| 최종등록 `최종등록`/`등록` | `enroll` | 최종등록 `등록포기`/`포기` → `decline`, 빈칸 → `''` 미정 |

- 병합/빈칸인 `성명·학교`는 forward-fill, 블록 사이 반복 머리글 행은 건너뜀, `졸업생` 구역은 이름이 매 줄 반복돼도 **한 학생**으로 묶음.
- 결과 칸이 비어 있고 `예비번호` 칸에만 값이 있으면 `예비`로 봅니다.
