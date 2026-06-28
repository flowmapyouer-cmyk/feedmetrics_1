import os
import re
import io
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

st.set_page_config(page_title="피드백 대시보드", layout="wide", page_icon="📋")

# ── 사이드바 우측 배치 CSS ────────────────────────────────────────────────────
st.markdown("""
<style>
[data-testid="stSidebar"] {
    position: fixed;
    right: 0;
    left: auto !important;
    border-left: 1px solid #e0e0e0;
}
.main > .block-container {
    margin-left: 1rem !important;
    margin-right: 22rem !important;
    padding-top: 1.5rem;
}
.stButton > button { border-radius: 6px; }
thead tr th { background-color: #f5f5f5; font-weight: 700; }
</style>
""", unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════════════════════════════
# 1. 날짜 파싱 – 모든 형식 → YYYY-MM-DD
# ═══════════════════════════════════════════════════════════════════════════════
def parse_date(s: str) -> str:
    s = str(s).strip()
    # YYYY-MM-DD  /  YYYY/MM/DD
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # YY.M.D  (예: 26.5.6)
    m = re.match(r"(\d{2})\.(\d{1,2})\.(\d{1,2})", s)
    if m:
        return f"20{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # M월 D일  /  M월 DD일
    m = re.match(r"(\d{1,2})월\s*(\d{1,2})일", s)
    if m:
        return f"2026-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return s  # 파싱 실패 시 원본 반환


# ═══════════════════════════════════════════════════════════════════════════════
# 2. 문의 유형 분류 (키워드 우선순위: 불만 > 칭찬 > 요청 > 문의)
# ═══════════════════════════════════════════════════════════════════════════════
_COMPLAINT = [
    "오류", "결제", "불만", "환불", "끊김", "고장", "느려요",
    "버그", "엉망", "에러", "취소당", "고쳐", "실망", "당황스",
    "튕겼", "누락", "안 빠져", "인식이 안", "안 되", "안되",
]
_PRAISE = [
    "좋아요", "친절", "맛있어요", "좋습니다", "마음에", "대박",
    "최고", "예뻐", "활기차", "편해요", "좋았습니다", "단골",
    "취향 저격", "부드럽", "기분이 좋", "귀여워", "원탑",
]
_REQUEST = [
    "해주세요", "있으면 좋겠", "있나요", "가능한가요", "언제까지",
    "확인 부탁", "추가해", "구매 가능", "협찬", "궁금",
]


def classify_type(content: str) -> str:
    c = str(content)
    for kw in _COMPLAINT:
        if kw in c:
            return "불만"
    for kw in _PRAISE:
        if kw in c:
            return "칭찬"
    for kw in _REQUEST:
        if kw in c:
            return "요청"
    return "문의"


# ═══════════════════════════════════════════════════════════════════════════════
# 3. 감정 상태 분류 (별점 우선, 없으면 키워드)
# ═══════════════════════════════════════════════════════════════════════════════
_POS_KW = [
    "좋아요", "친절", "맛있어요", "좋습니다", "마음에", "대박",
    "최고", "예뻐", "활기차", "편해요", "좋았습니다", "단골",
    "취향 저격", "부드럽", "기분이 좋", "귀여워", "원탑",
]
_NEG_KW = [
    "오류", "불만", "환불", "끊김", "고장", "버그", "엉망",
    "에러", "실망", "당황", "면박", "곤란", "큰일", "흐물거",
    "안 빠져", "취소당", "누락", "튕겼",
]
_EMOTION_STAR = {5: "매우 긍정", 4: "긍정", 3: "중립", 2: "부정", 1: "매우 부정"}
EMOTION_ORDER = ["매우 긍정", "긍정", "중립", "부정", "매우 부정"]
EMOTION_ICON  = {"매우 긍정": "🟢", "긍정": "🔵", "중립": "⚪", "부정": "🟠", "매우 부정": "🔴"}


def classify_emotion(star, content: str) -> str:
    if pd.notna(star):
        try:
            s = float(star)
            return _EMOTION_STAR.get(round(s), "중립")
        except ValueError:
            pass
    c = str(content)
    pos = sum(1 for kw in _POS_KW if kw in c)
    neg = sum(1 for kw in _NEG_KW if kw in c)
    if pos > neg:
        return "긍정"
    elif neg > pos:
        return "부정"
    return "중립"


# ═══════════════════════════════════════════════════════════════════════════════
# 4. 긴급도 분류
#   ① 별점 1~2 AND 감정 '매우 부정'
#   ② 문의유형 '불만'
#   ③ 최근 7일 이내 부정 후기 (부정 / 매우 부정)
# ═══════════════════════════════════════════════════════════════════════════════
def classify_urgency(row, latest: datetime) -> str:
    try:
        star    = float(row["별점"]) if pd.notna(row["별점"]) else None
        emotion = row["감정상태"]
        qtype   = row["문의유형"]
        d       = datetime.strptime(row["받은날짜"], "%Y-%m-%d")

        if star is not None and star <= 2 and emotion == "매우 부정":
            return "긴급"
        if qtype == "불만":
            return "긴급"
        if d >= (latest - timedelta(days=7)) and emotion in ("부정", "매우 부정"):
            return "긴급"
    except Exception:
        pass
    return "일반"


# ═══════════════════════════════════════════════════════════════════════════════
# 5. 전처리 파이프라인
# ═══════════════════════════════════════════════════════════════════════════════
def preprocess(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["받은날짜"] = df["받은날짜"].apply(parse_date)
    df["별점"]    = pd.to_numeric(df["별점"], errors="coerce")
    df["문의유형"] = df["내용"].apply(classify_type)
    df["감정상태"] = df.apply(lambda r: classify_emotion(r["별점"], r["내용"]), axis=1)

    valid_dates = []
    for d in df["받은날짜"]:
        try:
            valid_dates.append(datetime.strptime(d, "%Y-%m-%d"))
        except Exception:
            pass
    latest = max(valid_dates) if valid_dates else datetime.now()

    df["긴급도"] = df.apply(lambda r: classify_urgency(r, latest), axis=1)
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# 6. 세션 초기화
# ═══════════════════════════════════════════════════════════════════════════════
CSV_PATH = os.path.join(os.path.dirname(__file__), "Day3_과제_feedback.csv")

if "df" not in st.session_state:
    st.session_state.df = preprocess(pd.read_csv(CSV_PATH))


# ═══════════════════════════════════════════════════════════════════════════════
# 7. 사이드바 (우측)
# ═══════════════════════════════════════════════════════════════════════════════
with st.sidebar:
    st.markdown("## 📋 피드백 관리 시스템")
    st.divider()
    menu = st.radio(
        "메뉴",
        ["후기 업로드", "후기 관리", "긴급 요청사항"],
        label_visibility="collapsed",
    )
    st.divider()
    total   = len(st.session_state.df)
    urgent  = int((st.session_state.df["긴급도"] == "긴급").sum())
    st.metric("전체 후기", f"{total}건")
    st.metric("긴급 요청", f"{urgent}건", delta=None)


# ═══════════════════════════════════════════════════════════════════════════════
# 8-a. 긴급 우선순위 점수 산정
#   P1(1) : 별점 1~2 AND 매우 부정  → 즉시 처리
#   P2(2) : 문의유형 '불만'          → 당일 처리
#   P3(3) : 최근 7일 이내 부정 후기 → 48시간 내 처리
# ═══════════════════════════════════════════════════════════════════════════════
_PRIORITY_LABEL = {1: "🔴 P1", 2: "🟠 P2", 3: "🟡 P3"}


def assign_priority(row, latest: datetime) -> int:
    try:
        star    = float(row["별점"]) if pd.notna(row["별점"]) else None
        emotion = row["감정상태"]
        qtype   = row["문의유형"]
        d       = datetime.strptime(row["받은날짜"], "%Y-%m-%d")
        if star is not None and star <= 2 and emotion == "매우 부정":
            return 1
        if qtype == "불만":
            return 2
        if d >= (latest - timedelta(days=7)) and emotion in ("부정", "매우 부정"):
            return 3
    except Exception:
        pass
    return 3  # 긴급으로 분류됐으나 조건 판별 불가 → P3 기본값


def sort_urgent(df: pd.DataFrame) -> pd.DataFrame:
    valid_dates = []
    for d in df["받은날짜"]:
        try:
            valid_dates.append(datetime.strptime(d, "%Y-%m-%d"))
        except Exception:
            pass
    latest = max(valid_dates) if valid_dates else datetime.now()

    df = df.copy()
    df["_priority"] = df.apply(lambda r: assign_priority(r, latest), axis=1)
    df["_star_sort"] = df["별점"].fillna(99)           # 별점 없으면 후순위
    df = df.sort_values(
        ["_priority", "_star_sort", "받은날짜"],
        ascending=[True, True, False],
    )
    df["우선순위"] = df["_priority"].map(_PRIORITY_LABEL)
    df = df.drop(columns=["_priority", "_star_sort"])
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# 8-b. 공통 테이블 렌더링 함수
#    레이아웃: <상단: 필터 1,2,3  [삭제 버튼]>
#              <하단: 체크박스 | 번호 | 날짜 | 경로 | 별점 | 유형 | 감정 | 내용>
#    show_priority=True 시: 맨 앞에 우선순위 열 추가
# ═══════════════════════════════════════════════════════════════════════════════
def render_table(df_source: pd.DataFrame, key_prefix: str, show_priority: bool = False) -> None:
    # ── 필터 + 삭제 버튼 (상단) ──────────────────────────────────────────────
    col1, col2, col3, col4 = st.columns([2.2, 2.2, 2.2, 1.4])

    with col1:
        type_opts = ["전체"] + sorted(df_source["문의유형"].dropna().unique().tolist())
        sel_type  = st.selectbox("문의 유형", type_opts, key=f"{key_prefix}_f_type")

    with col2:
        avail_em = [e for e in EMOTION_ORDER if e in df_source["감정상태"].values]
        sel_em   = st.selectbox("감정 상태", ["전체"] + avail_em, key=f"{key_prefix}_f_em")

    with col3:
        path_opts = ["전체"] + sorted(df_source["경로"].dropna().unique().tolist())
        sel_path  = st.selectbox("경로", path_opts, key=f"{key_prefix}_f_path")

    with col4:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        delete_btn = st.button(
            "🗑️ 선택 삭제", key=f"{key_prefix}_del",
            type="primary", use_container_width=True,
        )

    # ── 필터 적용 ─────────────────────────────────────────────────────────────
    filtered = df_source.copy()
    if sel_type != "전체":
        filtered = filtered[filtered["문의유형"] == sel_type]
    if sel_em != "전체":
        filtered = filtered[filtered["감정상태"] == sel_em]
    if sel_path != "전체":
        filtered = filtered[filtered["경로"] == sel_path]

    st.caption(f"필터 결과: **{len(filtered)}건**")
    st.divider()

    # ── 컬럼 비율 / 헤더 레이블 (우선순위 열 유무에 따라 분기) ──────────────
    if show_priority:
        COL_W  = [0.4, 0.8, 0.5, 1.3, 1.0, 0.7, 1.0, 1.3, 2.4]
        LABELS = ["선택", "우선순위", "No", "받은날짜", "경로", "별점", "문의유형", "감정상태", "내용"]
    else:
        COL_W  = [0.4, 0.5, 1.3, 1.0, 0.7, 1.0, 1.3, 2.8]
        LABELS = ["선택", "No", "받은날짜", "경로", "별점", "문의유형", "감정상태", "내용"]

    # ── 헤더 ─────────────────────────────────────────────────────────────────
    hdr = st.columns(COL_W)
    for col, label in zip(hdr, LABELS):
        col.markdown(f"**{label}**")
    st.divider()

    # ── 데이터 행 ─────────────────────────────────────────────────────────────
    if filtered.empty:
        st.info("표시할 데이터가 없습니다.")
    else:
        for _, row in filtered.iterrows():
            idx = row.name
            rc  = st.columns(COL_W)
            offset = 0
            rc[0].checkbox("", key=f"{key_prefix}_cb_{idx}", label_visibility="collapsed")
            if show_priority:
                rc[1].markdown(f"**{row.get('우선순위', '')}**")
                offset = 1
            rc[1 + offset].write(int(row["id"]))
            rc[2 + offset].write(row["받은날짜"])
            rc[3 + offset].write(row["경로"])
            star_txt = (
                f"{'★' * int(row['별점'])}({int(row['별점'])})"
                if pd.notna(row["별점"]) else "—"
            )
            rc[4 + offset].write(star_txt)
            rc[5 + offset].write(row["문의유형"])
            em = row["감정상태"]
            rc[6 + offset].write(f"{EMOTION_ICON.get(em, '')} {em}")
            body = str(row["내용"])
            rc[7 + offset].write(body[:60] + ("…" if len(body) > 60 else ""))

    st.divider()

    # ── 삭제 처리 ─────────────────────────────────────────────────────────────
    if delete_btn:
        to_del = [
            row.name for _, row in filtered.iterrows()
            if st.session_state.get(f"{key_prefix}_cb_{row.name}", False)
        ]
        if to_del:
            st.session_state.df = st.session_state.df.drop(index=to_del)
            # 체크박스 상태 초기화
            for i in to_del:
                st.session_state.pop(f"{key_prefix}_cb_{i}", None)
            st.success(f"✅ {len(to_del)}개 항목이 삭제되었습니다.")
            st.rerun()
        else:
            st.warning("삭제할 항목을 먼저 선택해주세요.")


# ═══════════════════════════════════════════════════════════════════════════════
# 9. 페이지 라우팅
# ═══════════════════════════════════════════════════════════════════════════════

# ── 후기 업로드 ───────────────────────────────────────────────────────────────
if menu == "후기 업로드":
    st.title("후기 업로드")

    st.subheader("📂 파일 업로드")
    uploaded = st.file_uploader(
        "CSV 또는 Excel 파일을 선택하세요",
        type=["csv", "xlsx", "xls"],
        help="컬럼: id, 받은날짜, 경로, 별점, 내용",
    )
    if uploaded:
        try:
            if uploaded.name.lower().endswith(".csv"):
                new_df = pd.read_csv(uploaded)
            else:
                new_df = pd.read_excel(uploaded)
            new_df = preprocess(new_df)
            st.session_state.df = new_df
            st.success(f"✅ 업로드 완료: {len(new_df)}건 로드됨")
            st.dataframe(new_df.head(10), use_container_width=True)
        except Exception as e:
            st.error(f"파일 처리 오류: {e}")

    st.divider()

    st.subheader("🔗 URL 업로드")
    url_col, btn_col = st.columns([5, 1])
    with url_col:
        url_input = st.text_input(
            "CSV 파일 URL",
            placeholder="https://example.com/feedback.csv",
            label_visibility="collapsed",
        )
    with btn_col:
        url_btn = st.button("불러오기", use_container_width=True)

    if url_btn:
        if url_input.strip():
            try:
                new_df = pd.read_csv(url_input.strip())
                new_df = preprocess(new_df)
                st.session_state.df = new_df
                st.success(f"✅ URL 로드 완료: {len(new_df)}건")
                st.dataframe(new_df.head(10), use_container_width=True)
            except Exception as e:
                st.error(f"URL 불러오기 오류: {e}")
        else:
            st.warning("URL을 입력해주세요.")

    st.divider()
    st.subheader("🔄 기본 데이터로 초기화")
    if st.button("초기화", help="Day3_과제_feedback.csv 원본으로 복원"):
        st.session_state.df = preprocess(pd.read_csv(CSV_PATH))
        st.success("✅ 기본 데이터로 초기화되었습니다.")
        st.rerun()


# ── 후기 관리 ─────────────────────────────────────────────────────────────────
elif menu == "후기 관리":
    st.title("후기 관리")
    render_table(st.session_state.df, "manage")


# ── 긴급 요청사항 ─────────────────────────────────────────────────────────────
elif menu == "긴급 요청사항":
    st.title("🚨 긴급 요청사항")

    # ── 우선순위 가이드 (상시 노출) ──────────────────────────────────────────
    st.markdown("""
<div style="
    background:#fff8e1;
    border-left:5px solid #f9a825;
    border-radius:6px;
    padding:14px 18px;
    margin-bottom:16px;
    font-size:0.9rem;
    line-height:1.8;
">
<strong>📌 우선순위 적용 기준</strong><br>
<span style="color:#c62828">🔴 <strong>P1 최우선</strong></span> — 별점 1~2점 <em>AND</em> 감정 상태 <strong>매우 부정</strong> → 즉시 처리<br>
<span style="color:#e65100">🟠 <strong>P2 긴급</strong></span> &nbsp;— 문의 유형 <strong>불만</strong> (오류·결제·환불·끊김·고장·버그 등 키워드 포함) → 당일 처리 권장<br>
<span style="color:#f57f17">🟡 <strong>P3 주의</strong></span> &nbsp;— 최근 <strong>7일 이내</strong> 접수된 <strong>부정 / 매우 부정</strong> 후기 → 48시간 내 처리 권장<br>
<span style="color:#555; font-size:0.82rem;">※ 동일 우선순위 내: 별점 낮은 순 → 최신 접수 순으로 정렬</span>
</div>
""", unsafe_allow_html=True)

    urgent_df = sort_urgent(
        st.session_state.df[st.session_state.df["긴급도"] == "긴급"]
    )

    if urgent_df.empty:
        st.success("현재 긴급 요청사항이 없습니다. 🎉")
    else:
        st.error(f"처리 필요: **{len(urgent_df)}건**의 긴급 요청사항이 있습니다.")
        render_table(urgent_df, "urgent", show_priority=True)
