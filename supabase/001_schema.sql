-- 2027학년도 횡성인재육성관 수시 결과 입력 — Supabase 스키마
-- 기존 학습NAVI·9to10 프로젝트를 그대로 쓰되, 테이블 이름을 `susi_2027_` 로 새로 시작한다.
-- 기존 테이블(study_*, 그 밖의 어떤 테이블)은 건드리지 않는다.
--
-- 실행: Supabase 대시보드 > SQL Editor 에 이 파일 전체를 붙여넣고 한 번 실행.
--       여러 번 실행해도 안전하다(if not exists / drop policy if exists).
--
-- 보안 설계(RLS)
--   · 두 테이블 모두 RLS(Row Level Security)를 켜고 **anon·authenticated용 정책을 하나도 만들지 않는다.**
--     → anon 키(브라우저에 노출될 수 있는 키)로는 select/insert/update/delete 모두 거부된다.
--   · 앱은 서버(Streamlit Cloud Secrets)에만 두는 **service_role 키**로 PostgREST를 호출한다.
--     (service_role 은 RLS를 우회하는 서버 전용 키 — 절대 브라우저·GitHub에 넣지 않는다.)
--   · 추가로 PUBLIC·anon·authenticated 의 테이블 권한을 회수(revoke)하고 service_role 에만 허용한다.
--   · 학생 개인 링크의 토큰·비밀번호 해시·대학별 등급(grade)은 이 테이블에만 있고,
--     학생 화면은 앱 코드(db.STUDENT_APP_COLUMNS)에서 grade 열을 아예 조회하지 않는다.

create table if not exists public.susi_2027_students (
  id             text primary key,                       -- 's01' … (연번 기반)
  seq            integer not null,                       -- 연번(원천 엑셀 순서)
  school         text not null,                          -- 학교명
  name           text not null,                          -- 학생 이름
  cohort         text not null default '재학생'
                 check (cohort in ('재학생', '졸업생')),
  token          text not null unique,                   -- 개인링크 ?t= 토큰(16자리 hex, 추측 불가)
  password_salt  text not null,                          -- PBKDF2 솔트(hex 32자리)
  password_hash  text not null,                          -- PBKDF2-HMAC-SHA256 해시(hex 64자리) — 원문 비번 없음
  password_iter  integer not null default 120000
                 check (password_iter >= 10000),
  active         boolean not null default true,          -- false 면 링크 중지(로그인 거부)
  request_memo   text not null default '',               -- 학생이 적은 '지원 대학 추가·수정 요청'
  last_login_at  timestamptz,                            -- 마지막 본인 확인 성공 시각
  created_at     timestamptz not null default now(),
  updated_at     timestamptz
);

create table if not exists public.susi_2027_applications (
  id             text primary key,                       -- 'a001' … (원천 순서 기반)
  student_id     text not null references public.susi_2027_students(id) on delete cascade,
  sort_order     integer not null default 0,             -- 원천 엑셀 순서
  grade          numeric(5,2),                           -- 대학별 등급 ★원장님 전용 — 학생 화면·응답에 절대 넣지 않는다★
  university     text not null,                          -- 대학
  track          text not null default '',               -- 전형
  department     text not null default '',               -- 학과
  status         text not null default ''
                 check (status in ('', 'pass', 'extra', 'wait', 'fail')),
                 -- '' 미입력 / pass 합격 / extra 추합(추가 합격) / wait 예비 / fail 불합격
  waitlist_no    varchar(40) not null default '',        -- 예비번호(문자·숫자 허용: '13', '예비그룹b' …)
  final_enroll   text not null default ''
                 check (final_enroll in ('', 'enroll', 'decline')),
                 -- '' 미정 / enroll 최종등록 / decline 등록포기
  updated_at     timestamptz,                            -- 학생·원장님이 마지막으로 저장한 시각
  created_at     timestamptz not null default now()
);

create index if not exists idx_susi_2027_students_seq on public.susi_2027_students (seq);
create index if not exists idx_susi_2027_students_token on public.susi_2027_students (token);
create index if not exists idx_susi_2027_apps_student on public.susi_2027_applications (student_id, sort_order);
create index if not exists idx_susi_2027_apps_order on public.susi_2027_applications (sort_order);

comment on table  public.susi_2027_students is '2027학년도 횡성인재 수시 개인링크 앱 — 학생(토큰·비번 해시 포함). anon 접근 불가(RLS).';
comment on table  public.susi_2027_applications is '2027학년도 횡성인재 수시 지원 건별 결과. grade(대학별 등급)는 원장님 전용.';
comment on column public.susi_2027_applications.grade is '대학별 등급 — 원장님·내보내기 전용, 학생 화면·응답에 절대 포함하지 않는다.';

-- ── RLS: 켜고 anon·authenticated 정책은 만들지 않는다 ────────────────────
alter table public.susi_2027_students     enable row level security;
alter table public.susi_2027_applications enable row level security;
-- 혹시 예전에 만든 넓은 정책이 있으면 지운다(이름은 이 스키마가 만들지 않는 이름).
drop policy if exists susi_2027_students_anon_all     on public.susi_2027_students;
drop policy if exists susi_2027_applications_anon_all on public.susi_2027_applications;

-- ── 테이블 권한: PUBLIC·anon·authenticated 에서 회수, service_role 에만 허용 ──
revoke all on table public.susi_2027_students     from public;
revoke all on table public.susi_2027_applications from public;
revoke all on table public.susi_2027_students     from anon, authenticated;
revoke all on table public.susi_2027_applications from anon, authenticated;
grant select, insert, update, delete on table public.susi_2027_students     to service_role;
grant select, insert, update, delete on table public.susi_2027_applications to service_role;

-- (선택) 전용 SECURITY DEFINER RPC 만 열어 두고 싶다면 — 현재 앱은 쓰지 않는다.
-- 앱이 anon 키로 동작해야 하는 상황이 생기면 아래 함수처럼 "토큰으로 본인 지원 건만" 돌려주는
-- 좁은 함수만 만들고 anon 엔 execute 를 주는 방식을 권한다(테이블 직접 권한은 회수한 채로).
--
-- create or replace function public.susi_2027_student_apps(p_token text)
-- returns table (id text, university text, track text, department text,
--                status text, waitlist_no text, final_enroll text, updated_at timestamptz)
-- language sql security definer set search_path = public as $$
--   select a.id, a.university, a.track, a.department, a.status, a.waitlist_no, a.final_enroll, a.updated_at
--   from public.susi_2027_applications a
--   join public.susi_2027_students s on s.id = a.student_id
--   where s.token = p_token and s.active
--   order by a.sort_order;
-- $$;
-- revoke all on function public.susi_2027_student_apps(text) from public;
-- grant execute on function public.susi_2027_student_apps(text) to anon;

-- ── 실행 후 확인 (SQL Editor에서 결과로 보임) ─────────────────────────────
select
  (select count(*) from public.susi_2027_students)     as students,
  (select count(*) from public.susi_2027_applications) as applications;
-- 시드 SQL(downloads/2027_횡성인재_수시_Supabase_시드.sql)을 실행한 뒤에는
--   students > 0, applications > 0 으로 나와야 한다.
