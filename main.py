
import streamlit as st
import pandas as pd
import requests
import plotly.express as px
import plotly.graph_objects as go
from io import BytesIO

# --------------------------------------------------
# 기본 설정
# --------------------------------------------------
st.set_page_config(
    page_title="서울 장소별 시각 혼잡도 기록",
    page_icon="🕒",
    layout="wide"
)

CSV_URL = (
    "https://raw.githubusercontent.com/greatsong/modudata/"
    "main/data/seoul_congestion_log.csv"
)

REQUIRED_COLUMNS = [
    "시각", "코드", "지역명", "혼잡도",
    "인구min", "인구max", "위도", "경도"
]


# --------------------------------------------------
# CSV 불러오기
# --------------------------------------------------
@st.cache_data(ttl=300)
def load_data():
    response = requests.get(CSV_URL, timeout=30)
    response.raise_for_status()

    if not response.content:
        raise ValueError("CSV 파일의 내용이 비어 있습니다.")

    df = pd.read_csv(
        BytesIO(response.content),
        encoding="utf-8-sig",
        dtype={"코드": "string"}
    )

    if df.empty:
        raise ValueError("CSV 파일에 데이터 행이 없습니다.")

    missing_columns = [
        col for col in REQUIRED_COLUMNS
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            "필수 열이 없습니다: " + ", ".join(missing_columns)
        )

    # 원본값을 보관해 자료형 변환 실패 건수 계산
    raw_time = df["시각"].copy()
    raw_min = df["인구min"].copy()
    raw_max = df["인구max"].copy()

    # 시각을 날짜·시간 자료형으로 변환
    df["시각"] = pd.to_datetime(
        df["시각"],
        errors="coerce"
    )

    # 인구 데이터를 숫자형으로 변환
    df["인구min"] = pd.to_numeric(
        df["인구min"],
        errors="coerce"
    )

    df["인구max"] = pd.to_numeric(
        df["인구max"],
        errors="coerce"
    )

    # 위도·경도도 숫자형으로 변환
    df["위도"] = pd.to_numeric(
        df["위도"],
        errors="coerce"
    )

    df["경도"] = pd.to_numeric(
        df["경도"],
        errors="coerce"
    )

    # 실제 값이 있었지만 변환에 실패한 건수
    def conversion_failure_count(original, converted):
        original_text = original.astype("string").str.strip()

        has_value = (
            original.notna()
            & original_text.ne("")
        )

        return int((has_value & converted.isna()).sum())

    conversion_errors = {
        "시각": conversion_failure_count(
            raw_time, df["시각"]
        ),
        "인구min": conversion_failure_count(
            raw_min, df["인구min"]
        ),
        "인구max": conversion_failure_count(
            raw_max, df["인구max"]
        )
    }

    return df, conversion_errors


# --------------------------------------------------
# 화면 제목
# --------------------------------------------------
st.title("🕒 서울 장소별 시각 혼잡도 기록")
st.write(
    "서울 주요 장소의 혼잡도 기록을 불러와 "
    "장소별 시간대 인구 변화를 비교합니다."
)

st.caption(
    "자료 출처: GitHub - seoul_congestion_log.csv"
)

# 새로고침
if st.button("🔄 데이터 새로고침"):
    st.cache_data.clear()
    st.rerun()


# --------------------------------------------------
# 데이터 로딩 및 오류 안내
# --------------------------------------------------
try:
    with st.spinner("서울 혼잡도 기록을 불러오는 중입니다..."):
        df, conversion_errors = load_data()

except requests.exceptions.Timeout:
    st.error(
        "데이터를 불러오지 못했습니다. "
        "GitHub 서버 응답 시간이 초과되었습니다. "
        "잠시 후 다시 시도해 주세요."
    )
    st.stop()

except requests.exceptions.HTTPError as e:
    st.error(
        f"GitHub 서버에서 오류를 반환했습니다. "
        f"HTTP 상태 코드: {e.response.status_code}"
    )
    st.stop()

except requests.exceptions.ConnectionError:
    st.error(
        "인터넷 연결 또는 GitHub 서버 접속에 실패했습니다. "
        "네트워크 상태를 확인해 주세요."
    )
    st.stop()

except requests.exceptions.RequestException as e:
    st.error(f"데이터 요청 중 오류가 발생했습니다: {e}")
    st.stop()

except pd.errors.ParserError as e:
    st.error(
        "CSV 파일의 형식이 올바르지 않아 읽을 수 없습니다. "
        f"상세 내용: {e}"
    )
    st.stop()

except UnicodeDecodeError:
    st.error(
        "CSV 파일의 문자 인코딩이 UTF-8 형식이 아닙니다."
    )
    st.stop()

except Exception as e:
    st.error(
        f"데이터를 처리하는 중 오류가 발생했습니다: {e}"
    )
    st.stop()


# --------------------------------------------------
# 데이터 기본 정보
# --------------------------------------------------
valid_time = df["시각"].dropna()

if valid_time.empty:
    st.error("유효한 시각 데이터가 하나도 없습니다.")
    st.stop()

start_date = valid_time.min().strftime("%Y-%m-%d")
end_date = valid_time.max().strftime("%Y-%m-%d")

place_count = df["코드"].nunique()
total_rows = len(df)

st.subheader("데이터 기본 정보")

col1, col2, col3, col4 = st.columns(4)

col1.metric("기록 시작 날짜", start_date)
col2.metric("기록 마지막 날짜", end_date)
col3.metric("장소 수", f"{place_count:,}곳")
col4.metric("전체 행 수", f"{total_rows:,}행")


# --------------------------------------------------
# 자료형 변환 결과
# --------------------------------------------------
st.subheader("자료형 변환 결과")

st.write(
    "시각은 날짜·시간 자료형으로, 인구min과 인구max는 "
    "숫자형으로 변환했습니다. 코드는 숫자 계산을 하지 않도록 "
    "문자열 자료형으로 유지했습니다."
)

error_col1, error_col2, error_col3 = st.columns(3)

error_col1.metric(
    "시각 변환 실패",
    f"{conversion_errors['시각']:,}건"
)

error_col2.metric(
    "인구min 변환 실패",
    f"{conversion_errors['인구min']:,}건"
)

error_col3.metric(
    "인구max 변환 실패",
    f"{conversion_errors['인구max']:,}건"
)

if any(conversion_errors.values()):
    st.warning(
        "자료형 변환에 실패한 값은 해당 분석에서 "
        "사용할 수 없습니다."
    )
else:
    st.success("시각 및 인구 데이터 변환에 실패한 값이 없습니다.")


# --------------------------------------------------
# 장소 선택
# --------------------------------------------------
st.divider()
st.subheader("장소 선택")

place_table = (
    df[["코드", "지역명"]]
    .dropna(subset=["코드", "지역명"])
    .drop_duplicates()
    .sort_values("지역명")
)

if place_table.empty:
    st.error("선택할 수 있는 장소 정보가 없습니다.")
    st.stop()

# 지역명이 같은 경우에도 코드를 기준으로 구분
place_options = {
    f"{row['지역명']} ({row['코드']})": row["코드"]
    for _, row in place_table.iterrows()
}

selected_label = st.selectbox(
    "분석할 장소를 선택하세요.",
    options=list(place_options.keys())
)

selected_code = place_options[selected_label]

selected_name = place_table.loc[
    place_table["코드"] == selected_code,
    "지역명"
].iloc[0]

st.write(f"**선택한 장소: {selected_name}**")


# --------------------------------------------------
# 선택한 장소의 기록 추출
# --------------------------------------------------
place_df = df[
    df["코드"] == selected_code
].copy()

# 시각이 유효한 기록만 대상으로 중복 확인
place_with_time = place_df.dropna(
    subset=["시각"]
).copy()

# 중복 기준:
# 같은 장소(코드)에서 동일한 날짜·시각에 수집된 기록
duplicate_count = int(
    place_with_time.duplicated(
        subset=["코드", "시각"],
        keep="last"
    ).sum()
)

# 중복 기록이 있으면 가장 마지막 행만 남김
# 즉, 동일 장소·동일 시각의 중복 행은 마지막 행을 채택
place_deduplicated = place_with_time.drop_duplicates(
    subset=["코드", "시각"],
    keep="last"
).copy()


# --------------------------------------------------
# 중복 기록 안내
# --------------------------------------------------
st.subheader("중복 기록 확인")

if duplicate_count > 0:
    st.warning(
        f"동일 장소·동일 날짜 및 시각의 중복 기록이 "
        f"{duplicate_count:,}건 발견되었습니다."
    )

    st.write(
        "평균 계산 전에 중복 기록을 처리합니다. "
        "같은 장소와 동일한 날짜·시각을 하나의 기록으로 보고, "
        "**마지막 행만 남기고 나머지는 제외**합니다."
    )
else:
    st.success(
        "선택한 장소에서 동일 날짜·시각의 중복 기록이 없습니다."
    )


# --------------------------------------------------
# 시간대별 평균 계산
# --------------------------------------------------
# 시각과 인구max가 모두 유효한 기록만 사용
analysis_df = place_deduplicated.dropna(
    subset=["시각", "인구max"]
).copy()

# 0~23시 추출
analysis_df["시간"] = analysis_df["시각"].dt.hour

# 관측 날짜
analysis_df["관측날짜"] = (
    analysis_df["시각"].dt.date
)

# 시간별 평균, 기록 수, 서로 다른 관측 날짜 수
hourly = (
    analysis_df
    .groupby("시간")
    .agg(
        평균=("인구max", "mean"),
        기록수=("인구max", "count"),
        관측날짜수=("관측날짜", "nunique")
    )
    .reset_index()
)

# 0~23시 전체 시간대를 만들고 기록이 없는 시간은 NaN 유지
all_hours = pd.DataFrame({
    "시간": range(24)
})

hourly = all_hours.merge(
    hourly,
    on="시간",
    how="left"
)

# 평균을 0으로 채우지 않음
# 기록이 없는 시각은 NaN으로 유지

missing_hours = int(
    hourly["평균"].isna().sum()
)


# --------------------------------------------------
# 시간대별 그래프
# --------------------------------------------------
st.divider()
st.subheader("시간대별 추정 인구 상한의 평균")

st.write(
    f"**{selected_name}** 장소의 0시부터 23시까지 "
    "시간대별 추정 인구 상한의 평균입니다."
)

if analysis_df.empty:
    st.warning(
        "선택한 장소에는 시각과 인구max가 모두 유효한 "
        "기록이 없습니다. 그래프를 그릴 수 없습니다."
    )

else:
    chart_df = hourly.dropna(
        subset=["평균"]
    ).copy()

    fig = go.Figure()

    fig.add_trace(
        go.Bar(
            x=chart_df["시간"],
            y=chart_df["평균"],
            customdata=chart_df[
                ["기록수", "관측날짜수"]
            ].to_numpy(),
            marker_color="#2E86AB",
            hovertemplate=(
                "시각: %{x}시<br>"
                "추정 인구 상한의 평균: %{y:,.1f}명<br>"
                "기록 수: %{customdata[0]:,}건<br>"
                "서로 다른 관측 날짜 수: %{customdata[1]:,}일"
                "<extra></extra>"
            )
        )
    )

    fig.update_layout(
        title=(
            f"{selected_name} - "
            "시각별 추정 인구 상한의 평균"
        ),
        xaxis_title="시각",
        yaxis_title="추정 인구 상한의 평균",
        xaxis=dict(
            tickmode="linear",
            tick0=0,
            dtick=1,
            range=[-0.5, 23.5]
        ),
        yaxis=dict(
            rangemode="tozero"
        ),
        hovermode="closest",
        height=550
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    st.info(
        f"기록이 없는 시각은 총 **{missing_hours}개**입니다. "
        "해당 시각의 평균은 0으로 바꾸지 않고 비워 두었습니다."
    )

    st.caption(
        "위 평균은 중복 기록을 처리한 뒤 시각과 인구max가 "
        "유효한 상태로 남아 있는 기록만으로 계산한 값입니다. "
        "기록이 없거나 인구max를 숫자로 변환하지 못한 행은 "
        "평균 계산에 포함되지 않습니다."
    )


# --------------------------------------------------
# 시간대별 집계표
# --------------------------------------------------
st.divider()
st.subheader("시간대별 집계표")

display_df = hourly.copy()

display_df["시간"] = (
    display_df["시간"].astype(str) + "시"
)

display_df["평균"] = display_df["평균"].round(1)

display_df = display_df.rename(
    columns={
        "시간": "시각",
        "평균": "추정 인구 상한의 평균",
        "기록수": "기록 수",
        "관측날짜수": "서로 다른 관측 날짜 수"
    }
)

st.dataframe(
    display_df,
    use_container_width=True,
    hide_index=True
)

