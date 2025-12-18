import os
import streamlit as st
import pandas as pd
import numpy as np
import altair as alt

# =========================
# 설정
# =========================
CAPITAL = 1_000_000_000  # 10억 기준
LOOKBACK_H = 252
LOG_FILE = "signals_log.csv"

STEP_ALLOC = {
    "STEP0": 0.20,
    "STEP1": 0.20,
    "STEP2": 0.15,
    "STEP3": 0.15,
    "STEP4": 0.80,  # 남은 자금의 80%만 (20% 예비)
}

STOOQ_URL = "https://stooq.com/q/d/l/?s=soxx.us&i=d"

st.set_page_config(page_title="SOXX 장투 전략", layout="wide")
st.title("📊 SOXX 장투 전략 (완화 버전)")
st.caption("중요: 미국장 날짜(MarketDate)와 한국 날짜가 다를 수 있어요. 기록은 MarketDate + LoggedAtKST로 남깁니다.")

def eok(x: float) -> str:
    return f"{x/1e8:.2f}억"

def pct(x: float) -> str:
    return f"{x:.2f}%"

def money(x: float) -> str:
    return f"{x:,.2f}"

def now_kst_str() -> str:
    return (pd.Timestamp.utcnow() + pd.Timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S")

# =========================
# 데이터 로드
# =========================
@st.cache_data(ttl=3600)
def load_stooq(url: str) -> pd.DataFrame:
    df = pd.read_csv(url)
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.sort_values("Date").set_index("Date")
    return df

st.sidebar.header("보기 옵션")
range_mode = st.sidebar.radio("차트 구간", ["최근 3년", "전체"], index=0)

colA, colB = st.sidebar.columns(2)
if colA.button("데이터 새로고침"):
    st.cache_data.clear()
    st.rerun()

# =========================
# 로그 로드/정리/저장
# =========================
def load_log() -> pd.DataFrame:
    if not os.path.exists(LOG_FILE):
        return pd.DataFrame(columns=["MarketDate", "LoggedAtKST", "STEP", "Amount"])

    lg = pd.read_csv(LOG_FILE)

    # 예전 컬럼명 호환
    if "MarketDate" not in lg.columns and "Date" in lg.columns:
        lg = lg.rename(columns={"Date": "MarketDate"})
    if "LoggedAtKST" not in lg.columns:
        lg["LoggedAtKST"] = ""

    lg["MarketDate"] = pd.to_datetime(lg["MarketDate"], errors="coerce")
    lg["STEP"] = lg["STEP"].astype(str)
    if "Amount" not in lg.columns:
        lg["Amount"] = 0.0

    # LoggedAtKST가 비어있으면 임시로 채움(정렬/중복제거용)
    lg["LoggedAtKST"] = lg["LoggedAtKST"].astype(str)
    lg.loc[lg["LoggedAtKST"].str.strip().eq(""), "LoggedAtKST"] = "1900-01-01 00:00:00"

    return lg

def save_log(lg: pd.DataFrame):
    lg2 = lg.copy()
    lg2["MarketDate"] = pd.to_datetime(lg2["MarketDate"], errors="coerce")
    lg2.to_csv(LOG_FILE, index=False)

def dedupe_log_keep_last(lg: pd.DataFrame) -> pd.DataFrame:
    """
    같은 (MarketDate, STEP) 중복은 마지막 1개만 남김
    """
    if lg.empty:
        return lg

    tmp = lg.copy()
    tmp["LoggedAtKST_dt"] = pd.to_datetime(tmp["LoggedAtKST"], errors="coerce")
    tmp = tmp.sort_values(["MarketDate", "STEP", "LoggedAtKST_dt"], ascending=[True, True, True])
    tmp = tmp.drop_duplicates(subset=["MarketDate", "STEP"], keep="last")
    tmp = tmp.drop(columns=["LoggedAtKST_dt"])
    return tmp

# 사이드바: 기록 전체 삭제 버튼
if colB.button("기록 전체 삭제"):
    if os.path.exists(LOG_FILE):
        os.remove(LOG_FILE)
    st.sidebar.success("기록을 전부 삭제했음.")
    st.rerun()

log = load_log()
# 들어오자마자 중복 정리해서 화면/계산을 깔끔하게
log = dedupe_log_keep_last(log)
save_log(log)

# =========================
# 가격 데이터
# =========================
df = load_stooq(STOOQ_URL).copy()

need = {"Open", "High", "Low", "Close", "Volume"}
if not need.issubset(df.columns):
    st.error("데이터에 Open/High/Low/Close/Volume 컬럼이 필요합니다.")
    st.stop()

df = df.dropna(subset=["Close", "Volume"]).copy()
if len(df) < 260:
    st.warning("252거래일 이상 데이터가 필요합니다.")
    st.stop()

# 지표
df["H"] = df["Close"].rolling(LOOKBACK_H, min_periods=LOOKBACK_H).max()
df["MA10"] = df["Close"].rolling(10).mean()
df["MA20"] = df["Close"].rolling(20).mean()
df["VMA20"] = df["Volume"].rolling(20).mean()
df["VR"] = df["Volume"] / df["VMA20"]

# 오늘 값
t = len(df) - 1
market_date = df.index[t]
C = float(df["Close"].iloc[t])
H = float(df["H"].iloc[t])
MA10 = float(df["MA10"].iloc[t]) if np.isfinite(df["MA10"].iloc[t]) else np.nan
MA20 = float(df["MA20"].iloc[t]) if np.isfinite(df["MA20"].iloc[t]) else np.nan
VOL = float(df["Volume"].iloc[t])
VMA20 = float(df["VMA20"].iloc[t]) if np.isfinite(df["VMA20"].iloc[t]) else np.nan
VR = float(df["VR"].iloc[t]) if np.isfinite(df["VR"].iloc[t]) else np.nan

dd = (C / H - 1.0) * 100.0

# 트리거 가격
trig0 = 0.97 * H
trig1 = 0.90 * H
trig2 = 0.82 * H
trig3 = 0.75 * H

# =========================
# STEP 조건 (장투 완화)
# =========================
cond0 = (dd <= -3.0) or (np.isfinite(MA20) and C > MA20)
cond1 = (dd <= -10.0)
cond2 = (dd <= -18.0)
cond3 = (dd <= -25.0)

cond4A = np.isfinite(MA10) and np.isfinite(MA20) and (C > MA10) and (MA10 > MA20)
cond4B = False
if t >= 2:
    l0 = float(df["Low"].iloc[t-2])
    l1 = float(df["Low"].iloc[t-1])
    l2 = float(df["Low"].iloc[t])
    cond4B = (l1 >= l0) and (l2 >= l1)
cond4 = (cond4A or cond4B)

vol_bonus = np.isfinite(VMA20) and (VOL > VMA20)

# =========================
# 추천 STEP
# =========================
done = set(log["STEP"].astype(str).tolist())
used = float(log["Amount"].sum()) if not log.empty else 0.0
remain = max(CAPITAL - used, 0.0)

recommend_step = None
why = []

if "STEP3" not in done and cond3:
    recommend_step = "STEP3"; why.append("고점 대비 -25% 이상")
elif "STEP2" not in done and cond2:
    recommend_step = "STEP2"; why.append("고점 대비 -18% 이상")
elif "STEP1" not in done and cond1:
    recommend_step = "STEP1"; why.append("고점 대비 -10% 이상")
elif "STEP0" not in done and cond0:
    recommend_step = "STEP0"; why.append("장투 코어: -3% 조정 또는 20일선 위")
elif "STEP4" not in done and cond4:
    recommend_step = "STEP4"; why.append("확인매수: 추세 좋음 또는 바닥 단단")

if vol_bonus:
    why.append("거래량이 평균보다 많음(보너스)")

def amount_for_step(step: str) -> float:
    if step == "STEP4":
        return remain * STEP_ALLOC["STEP4"]
    return CAPITAL * STEP_ALLOC[step]

recommend_amount = amount_for_step(recommend_step) if recommend_step else 0.0

# =========================
# 대시보드
# =========================
st.subheader("📌 오늘 숫자")
m1, m2, m3, m4, m5, m6 = st.columns(6)
m1.metric("미국장 날짜(MarketDate)", str(market_date.date()))
m2.metric("오늘 종가", money(C))
m3.metric("252일 최고가(H)", money(H))
m4.metric("고점 대비", pct(dd))
m5.metric("20일선(MA20)", money(MA20) if np.isfinite(MA20) else "n/a")
m6.metric("거래량(오늘/평균)", f"{VR:.2f}배" if np.isfinite(VR) else "n/a")

st.subheader("🧭 오늘 결론")
if recommend_step is None:
    st.info("오늘은 신호 없음(대기)")
else:
    st.success(f"✅ 오늘 신호: {recommend_step}")
    st.info("왜냐면:\n- " + "\n- ".join(why) + f"\n\n권장 금액: **{eok(recommend_amount)}**")

st.caption(
    f"다음 가격 기준(고점 H 기준): "
    f"STEP0≈{money(trig0)} / STEP1≈{money(trig1)} / STEP2≈{money(trig2)} / STEP3≈{money(trig3)}"
)

# =========================
# STEP 표
# =========================
st.subheader("✅ STEP 조건이 오늘 맞는지")

def yn(x: bool) -> str:
    return "✅" if x else "❌"

rows = [
    ("STEP0", yn(cond0), "장투 코어: -3%만 조정 와도 OK, 또는 20일선 위면 OK", "완료" if "STEP0" in done else "미실행"),
    ("STEP1", yn(cond1), "조정: 고점 대비 -10% 이상", "완료" if "STEP1" in done else "미실행"),
    ("STEP2", yn(cond2), "심화조정: 고점 대비 -18% 이상", "완료" if "STEP2" in done else "미실행"),
    ("STEP3", yn(cond3), "폭락세일: 고점 대비 -25% 이상", "완료" if "STEP3" in done else "미실행"),
    ("STEP4", yn(cond4), "확인매수: (10/20일선 추세 좋음) 또는 (3일 저점이 더 안 내려감)", "완료" if "STEP4" in done else "미실행"),
]
st.dataframe(pd.DataFrame(rows, columns=["STEP", "오늘 조건", "설명(쉽게)", "내 상태"]),
             use_container_width=True, hide_index=True)

st.caption("거래량은 막는 조건이 아니라 ‘신뢰도 보너스’로만 사용합니다.")

# =========================
# 기록 UI (버튼 항상 보이게)
# =========================
st.subheader("🧾 매수 기록")

if recommend_step is None:
    st.caption("오늘은 추천 STEP이 없어서 기록 버튼이 없음.")
else:
    # 이미 기록이 있어도 버튼을 없애지 말고 "갱신" 버튼을 제공
    has_row = False
    if not log.empty:
        has_row = bool(((log["MarketDate"] == market_date) & (log["STEP"] == recommend_step)).any())

    if has_row:
        st.warning("이 STEP은 이미 기록이 있음. 아래 버튼은 '최신 시간으로 갱신'합니다.")
        btn_text = f"기록 갱신: {recommend_step} ({eok(recommend_amount)})"
    else:
        st.warning("실제로 매수했을 때만 누르기 (누르면 기록이 남음)")
        btn_text = f"기록 추가: {recommend_step} ({eok(recommend_amount)})"

    if st.button(btn_text):
        # 기존 (MarketDate, STEP) 있으면 삭제 후 1개만 다시 저장(중복 방지)
        lg = load_log()
        lg = lg[~((pd.to_datetime(lg["MarketDate"], errors="coerce") == market_date) & (lg["STEP"].astype(str) == recommend_step))].copy()

        new_row = pd.DataFrame([{
            "MarketDate": market_date,
            "LoggedAtKST": now_kst_str(),
            "STEP": recommend_step,
            "Amount": float(recommend_amount),
        }])

        lg = pd.concat([lg, new_row], ignore_index=True)
        lg = dedupe_log_keep_last(lg)
        save_log(lg)
        st.success("기록 완료(중복 없이 1개만 유지).")
        st.rerun()

# 기록 테이블
log = load_log()
log = dedupe_log_keep_last(log)
save_log(log)

if log.empty:
    st.caption("아직 기록 없음")
else:
    show = log.copy()
    show["금액(억)"] = show["Amount"] / 1e8
    show["MarketDate"] = pd.to_datetime(show["MarketDate"], errors="coerce")
    show = show.sort_values(["MarketDate", "LoggedAtKST"], ascending=False)

    st.dataframe(
        show[["MarketDate", "LoggedAtKST", "STEP", "금액(억)"]],
        use_container_width=True,
        hide_index=True
    )

# =========================
# 차트 + 점
# =========================
st.subheader("📈 차트 + 내 기록 점")

plot_df = df[["Close"]].reset_index().rename(columns={"Date": "date", "Close": "close"})
if range_mode == "최근 3년":
    cutoff = plot_df["date"].max() - pd.Timedelta(days=365*3)
    plot_df = plot_df[plot_df["date"] >= cutoff].copy()

line = alt.Chart(plot_df).mark_line().encode(
    x=alt.X("date:T", title="날짜"),
    y=alt.Y("close:Q", title="종가")
)

if not log.empty:
    log2 = log.copy()
    log2["date"] = pd.to_datetime(log2["MarketDate"], errors="coerce")
    pts = log2.merge(plot_df, on="date", how="inner")
    pts["금액(억)"] = pts["Amount"] / 1e8
    points = alt.Chart(pts).mark_circle(size=90).encode(
        x="date:T",
        y="close:Q",
        tooltip=["date:T", "LoggedAtKST:N", "STEP:N", "금액(억):Q"]
    )
    st.altair_chart(line + points, use_container_width=True)
else:
    st.altair_chart(line, use_container_width=True)

# =========================
# 요약
# =========================
st.markdown("---")
st.subheader("📌 사용법")
st.markdown("""
- 버튼을 여러 번 눌러도 **같은 (MarketDate, STEP)은 1개만 남게** 했음
- 필요 없어진 기록은 **사이드바 '기록 전체 삭제'**로 한번에 초기화 가능
- 버튼이 사라지지 않고, 이미 기록이 있으면 **'기록 갱신'**으로 바뀜
""")
