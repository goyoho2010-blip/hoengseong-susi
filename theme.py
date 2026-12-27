"""화면 스타일 — 학생(모바일 390px 우선)·원장님(넓은 화면) 공용.

9to10(인재관 자습 앱)과 같은 계열: 라이트 배경 + 짙은 남색 카드 + 금색 포인트.
외부 폰트·CDN 없이 시스템 글꼴만 쓴다(학교 와이파이·외부 차단 환경에서도 그대로 보인다).
"""

from __future__ import annotations

BASE_CSS = """
:root{--navy:#0f172a;--slate:#1e293b;--ink:#16213a;--muted:#64748b;--line:#dbe3ef;
  --amber:#f59e0b;--amber-d:#b45309;--bg:#f4f7fc;--card:#ffffff;--soft:#e9eef7;}
html,body,.stApp{font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic","맑은 고딕",sans-serif;}
.stApp{background:var(--bg);color:var(--ink);}
[data-testid="stHeader"],[data-testid="stToolbar"]{display:none!important;}
#MainMenu,footer{visibility:hidden;}
.block-container{padding-top:1.1rem!important;padding-bottom:3rem!important;}
[data-testid="stAppViewContainer"] p,[data-testid="stAppViewContainer"] label{color:var(--ink);}
[data-testid="stWidgetLabel"] p{font-size:12.5px!important;font-weight:800!important;color:#475569!important;letter-spacing:-.1px;}

/* ── 히어로(상단 안내) ─────────────────────────────── */
.hero{background:linear-gradient(120deg,#0f172a 0%,#1e293b 62%,#334155 100%);color:#fff;
  padding:16px 18px;border-radius:16px;display:flex;align-items:center;justify-content:space-between;
  gap:14px;box-shadow:0 10px 26px rgba(15,23,42,.18);word-break:keep-all;}
.hero h2{color:#fff!important;margin:2px 0 3px!important;padding:0!important;font-size:21px!important;
  letter-spacing:-.4px;line-height:1.25;font-weight:900;}
.hero-school{font-size:13px;font-weight:700;color:#cbd5e1;margin-left:6px;}
.hero-kicker{font-size:10.5px;line-height:1.5;letter-spacing:2px;color:#fbbf24!important;font-weight:900;margin:0!important;}
.hero-sub{font-size:12.5px;line-height:1.5;color:#cbd5e1!important;margin:0!important;}
.hero-sub b{color:#fbbf24!important;}
.hero-right{text-align:right;color:#f8fafc!important;font-size:11.5px;line-height:1.5;white-space:nowrap;}
.hero-right b{color:#fbbf24!important;font-size:19px;}
.prog{height:8px;background:#e2e8f0;border-radius:999px;margin-top:10px;overflow:hidden;}
.prog>i{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,#f59e0b,#fbbf24);}

.login-hero{background:linear-gradient(135deg,#0f172a,#1e2a44);border-radius:16px;color:#fff;
  padding:24px 18px 22px;margin-bottom:12px;text-align:center;word-break:keep-all;
  box-shadow:0 10px 26px rgba(15,23,42,.18);}
.login-hero h2{color:#fff!important;margin:6px 0 6px!important;font-size:23px!important;line-height:1.3;
  letter-spacing:-.4px;text-align:center;font-weight:900;}
.lh-kicker{font-size:10.5px;letter-spacing:2.6px;color:#fbbf24!important;font-weight:900;text-align:center;margin:0!important;}
.lh-sub{font-size:13px;color:#cbd5e1!important;line-height:1.65;text-align:center;margin:0!important;}
.lh-sub b{color:#fff!important;}

/* ── 패널·안내 ─────────────────────────────────────── */
.panel{background:#fff;border:1px solid #dde5f1;border-radius:14px;padding:14px 16px;
  box-shadow:0 3px 14px rgba(15,23,42,.05);}
.hint{background:#eef4ff;border:1px solid #cddcf7;border-radius:10px;padding:9px 12px;font-size:12.5px;line-height:1.55;color:#1e3a8a!important;}
.warn{background:#fff7ed;border:1px solid #fed7aa;border-radius:10px;padding:9px 12px;font-size:12.5px;line-height:1.55;color:#9a3412!important;}
.empty-note{font-size:12.5px;color:#94a3b8!important;padding:14px 0;text-align:center;}
.section-title{border-left:5px solid var(--amber);padding-left:10px;margin:16px 0 8px;color:#0f172a!important;
  font-size:17px;font-weight:900;}
.footnote{font-size:11.5px;color:#94a3b8!important;text-align:center;line-height:1.6;margin-top:14px;}

/* ── 학생 지원 카드 ────────────────────────────────── */
div[class*="st-key-card_"]{background:#fff;border:1px solid #dde5f1!important;border-radius:16px!important;
  padding:14px 15px 12px!important;box-shadow:0 4px 16px rgba(15,23,42,.06);gap:.45rem!important;}
.app-head{margin-bottom:2px;}
.app-title-row{display:flex;align-items:flex-start;justify-content:space-between;gap:8px;flex-wrap:wrap;}
.app-univ{font-size:18px;font-weight:900;color:#0f172a;letter-spacing:-.3px;line-height:1.25;}
.app-badges{display:flex;gap:4px;flex-wrap:wrap;align-items:center;}
.app-track{font-size:12.5px;color:#334155;margin-top:3px;font-weight:700;}
.app-dept{font-size:13.5px;color:#0f172a;margin-top:1px;font-weight:800;word-break:keep-all;}
.app-meta{font-size:11px;color:#94a3b8;margin-top:4px;}
.wl-chip{display:inline-block;font-size:11px;font-weight:800;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;}
.wait-hint{background:#fff7ed;border:1px solid #fdba74;border-radius:10px;padding:8px 11px;font-size:12.5px;
  color:#9a3412!important;font-weight:700;line-height:1.45;margin:2px 0 2px;}

/* 배지 */
.badge{display:inline-block;font-size:11.5px;font-weight:900;padding:2px 9px;border-radius:999px;
  background:#e2e8f0;color:#475569;white-space:nowrap;}
.badge-pass{background:#d1fae5;color:#065f46;}
.badge-extra{background:#dbeafe;color:#1e40af;}
.badge-wait{background:#fef3c7;color:#92400e;}
.badge-fail{background:#f1f5f9;color:#64748b;}
.badge-none{background:#f1f5f9;color:#94a3b8;}
.badge-enroll{background:#d1fae5;color:#065f46;}
.badge-decline{background:#fee2e2;color:#991b1b;}
.badge-finalnone{background:#f1f5f9;color:#94a3b8;}
.badge-memo{background:#ede9fe;color:#5b21b6;}
.badge-off{background:#fee2e2;color:#991b1b;}
.badge-on{background:#d1fae5;color:#065f46;}

/* 학생 카드 안 결과 선택 — 5개를 한 줄에 꽉 차게(390px에서도 줄바꿈 없이) */
div[class*="st-key-card_"] div.stButtonGroup > div[role="radiogroup"]{display:flex!important;flex-wrap:nowrap!important;gap:4px!important;width:100%!important;}
div[class*="st-key-card_"] div.stButtonGroup > div[role="radiogroup"] > button[data-variant="segmented_control"]{flex:1 1 0!important;min-width:0!important;padding:4px 2px!important;height:34px!important;}
div[class*="st-key-card_"] div.stButtonGroup > div[role="radiogroup"] > button p{font-size:13px!important;white-space:nowrap;font-weight:700;}
div[class*="st-key-card_"] [data-testid="stWidgetLabel"]{margin-top:1px;margin-bottom:0;}

/* Streamlit 컨트롤 다듬기 */
div[role="radiogroup"]{gap:4px 14px;flex-wrap:wrap;}
div[role="radiogroup"] label{font-weight:700;}
[data-testid="stButton"] button,[data-testid="stDownloadButton"] button,[data-testid="stFormSubmitButton"] button{border-radius:11px;font-weight:800;}
[data-testid="stTextInput"] input,[data-testid="stTextArea"] textarea,[data-testid="stNumberInput"] input{border-radius:10px;}
div[data-testid="stForm"]{border:1px solid #dde5f1;border-radius:16px;padding:14px 14px 10px;background:#fff;
  box-shadow:0 4px 16px rgba(15,23,42,.05);}
"""

STUDENT_CSS = """
.block-container{max-width:720px!important;}
.hero{margin-bottom:10px;}
@media (max-width:480px){
  .block-container{padding-left:.8rem!important;padding-right:.8rem!important;}
  .hero{padding:13px 14px;border-radius:14px;}
  .hero h2{font-size:19px!important;}
  .app-univ{font-size:17px;}
  div[class*="st-key-card_"]{padding:12px 12px 10px!important;border-radius:14px!important;}
  .section-title{font-size:16px;}
}
"""

ADMIN_CSS = """
.block-container{max-width:1500px!important;padding-left:1.3rem!important;padding-right:1.3rem!important;}
.hero{margin-bottom:12px;}

/* 요약 카드 */
.cards-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:8px;margin:10px 0 4px;}
.stat{background:#fff;border:1px solid #dde5f1;border-radius:13px;padding:10px 12px;box-shadow:0 3px 12px rgba(15,23,42,.04);
  border-top:4px solid #cbd5e1;}
.stat .lab{font-size:11px;font-weight:800;color:#64748b;letter-spacing:.1px;}
.stat .num{font-size:24px;font-weight:900;color:#0f172a;line-height:1.25;letter-spacing:-.5px;}
.stat .sub{font-size:10.5px;color:#94a3b8;font-weight:700;}
.stat-navy{border-top-color:#16213a;}
.stat-amber{border-top-color:#f59e0b;}
.stat-green{border-top-color:#10b981;}
.stat-blue{border-top-color:#3b82f6;}
.stat-red{border-top-color:#ef4444;}
.stat-slate{border-top-color:#94a3b8;}
.stat-green .num{color:#047857;}
.stat-blue .num{color:#1d4ed8;}
.stat-amber .num{color:#b45309;}
.stat-red .num{color:#b91c1c;}
.stat-slate .num{color:#64748b;}

/* 표 */
.table-wrap{overflow-x:auto;background:#fff;border:1px solid #dde5f1;border-radius:13px;margin:6px 0 10px;
  box-shadow:0 3px 12px rgba(15,23,42,.04);}
table.susi{border-collapse:collapse;width:100%;font-size:12.5px;}
table.susi th{background:#16213a;color:#fff;font-weight:800;padding:8px 8px;text-align:center;white-space:nowrap;
  position:sticky;top:0;font-size:11.5px;letter-spacing:.1px;}
table.susi td{padding:7px 8px;border-bottom:1px solid #eef2f8;vertical-align:middle;}
table.susi tr.grp-b td{background:#f7f9fd;}
table.susi tr:hover td{background:#fffbeb;}
table.susi td.c{text-align:center;white-space:nowrap;}
table.susi td.l{text-align:left;}
table.susi td.name{font-weight:800;color:#0f172a;white-space:nowrap;}
table.susi td.wl{font-weight:800;color:#92400e;text-align:center;}
table.susi td.grade{text-align:center;font-variant-numeric:tabular-nums;color:#334155;}
table.susi td.memo{color:#5b21b6;font-size:11.5px;max-width:260px;}
table.susi td.ts{color:#64748b;font-size:11px;text-align:center;white-space:nowrap;}
table.susi tfoot td{font-weight:900;background:#e9eef7;border-top:2px solid #cbd5e1;}
.count-line{font-size:12px;color:#64748b;font-weight:700;margin:2px 0 4px;}

.login-box{max-width:430px;margin:0 auto;}
"""


def inject(st_module, *, admin: bool = False) -> None:
    """앱 CSS 주입."""
    css = BASE_CSS + (ADMIN_CSS if admin else STUDENT_CSS)
    st_module.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
