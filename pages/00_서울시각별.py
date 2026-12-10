
import streamlit as st
import pandas as pd
import plotly.express as px
import requests
from io import BytesIO


# =====================================================
# 페이지 기본 설정
# =====================================================

st.set_page_config(
    page_title="서울 장소별 시간대 혼잡도",
    page_icon="🕒",
    layout="wide"
)

CSV_URL = (
    "https://raw.githubusercontent.com/"
    "greatsong/modudata/main/data/seoul_congestion_log.csv"
)


# =====================================================
# 데이터 불러오기
# =====================================================

@st.cache_data(ttl=300, show_spinner=False)
def load_data():

    response = requests.get(
        CSV_URL,
        timeout=30
    )

    response.raise_for_status()

    df = pd.read_csv(
        BytesIO(response.content),
        encoding="utf-8",
        dtype={"코드": "string"},
        keep_default_na=False
    )

    required_columns = [
        "시각",
        "코드",
        "지역명",
        "혼잡도",
        "인구min",
        "인구max",
        "위도",
        "경도"
    ]

    missing_columns = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            "CSV에 필요한 열이 없습니다: "
            + ", ".join(missing_columns)
        )

    # 필요한 열만 사용
    df = df[required_columns].copy()

    # 코드는 문자열로 유지
    df["코드"] = df["코드"].astype("string")

    return df


# =====================================================
# 데이터 자료형 변환 및 변환 실패 건수 계산
# =====================================================

def convert_data_types(df):

    df = df.copy()

    conversion_errors = {}

    missing_values = {}

    # -------------------------------------------------
    # 시각: 날짜 및 시간 자료형
    # -------------------------------------------------

    raw_time = df["시각"].astype("string").str.strip()

    empty_time = (
        raw_time.isna()
        | raw_time.eq("")
    )

    df["시각"] = pd.to_datetime(
        raw_time,
        errors="coerce"
    )

    conversion_errors["시각"] = int(
        (df["시각"].isna() & ~empty_time).sum()
    )

    missing_values["시각"] = int(
        empty_time.sum()
    )

    # -------------------------------------------------
    # 인구min, 인구max: 숫자 자료형
    # -------------------------------------------------

    for col in ["인구min", "인구max"]:

        raw = df[col].astype("string").str.strip()

        empty = (
            raw.isna()
            | raw.eq("")
        )

        # 쉼표 제거 후 숫자로 변환
        cleaned = raw.str.replace(
            ",",
            "",
            regex=False
        )

        converted = pd.to_numeric(
            cleaned,
            errors="coerce"
        )

        conversion_errors[col] = int(
            (converted.isna() & ~empty).sum()
        )

        missing_values[col] = int(
            empty.sum()
        )

        df[col] = converted

    # -------------------------------------------------
    # 위도, 경도: 숫자 자료형
    # -------------------------------------------------

    for col in ["위도", "경도"]:

        raw = df[col].astype("string").str.strip()

        cleaned = raw.str.replace(
            ",",
            "",
            regex=False
        )

        df[col] = pd.to_numeric(
            cleaned,
            errors="coerce"
        )

    # 코드가 숫자로 변환되지 않았는지 확인
    df["코드"] = df["코드"].astype("string")

    return df, conversion_errors, missing_values


# =====================================================
# 중복 기록 처리
# =====================================================

def remove_duplicate_observations(df):

    """
    같은 장소 코드와 정확히 같은 시각의 기록을 하나의 관측으로 묶는다.

    중복 기록의 인구max는 평균으로 계산한다.
    서로 다른 수집 시각은 각각 별개의 관측으로 유지한다.
    """

    valid = df.dropna(
        subset=["시각"]
    ).copy()

    duplicate_mask = valid.duplicated(
        subset=["코드", "시각"],
        keep=False
    )

    duplicate_rows = int(
        valid.duplicated(
            subset=["코드", "시각"],
            keep="first"
        ).sum()
    )

    duplicate_groups = int(
        valid.loc[duplicate_mask]
        .groupby(["코드", "시각"])
        .ngroups
    )

    # 동일 장소 + 동일 시각을 하나의 관측으로 통합
    deduplicated = (
        valid.groupby(
            ["코드", "지역명", "시각"],
            as_index=False,
            dropna=False
        )
        .agg(
            인구max=("인구max", "mean"),
            원본기록수=("인구max", "size")
        )
    )

    return (
        deduplicated,
        duplicate_rows,
        duplicate_groups
    )


# =====================================================
# 시간대별 통계 계산
# =====================================================

def calculate_hourly_average(df, selected_code):

    selected = df[
        df["코드"] == selected_code
    ].copy()

    # 시각이 정상적으로 변환된 기록만 사용
    selected = selected.dropna(
        subset=["시각"]
    )

    # 동일 장소 + 동일 시각 중복 기록 통합
    deduplicated, duplicate_rows, duplicate_groups = (
        remove_duplicate_observations(selected)
    )

    # 인구max가 정상적으로 변환된 기록만 평균 계산에 사용
    valid = deduplicated.dropna(
        subset=["인구max"]
    ).copy()

    if not valid.empty:

        valid["시간"] = valid["시각"].dt.hour

        valid["관측날짜"] = valid["시각"].dt.date

        hourly = (
            valid.groupby("시간")
            .agg(
                평균인구max=("인구max", "mean"),
                기록수=("시각", "count"),
                관측날짜수=("관측날짜", "nunique")
            )
        )

    else:

        hourly = pd.DataFrame(
            columns=[
                "평균인구max",
                "기록수",
                "관측날짜수"
            ]
        )

    # 0시부터 23시까지 모든 시간 생성
    all_hours = pd.Index(
        range(24),
        name="시간"
    )

    hourly = hourly.reindex(all_hours)

    # 기록이 없는 시간은 평균을 0으로 바꾸지 않는다.
    hourly["평균인구max"] = pd.to_numeric(
        hourly["평균인구max"],
        errors="coerce"
    )

    hourly["기록수"] = (
        hourly["기록수"]
        .fillna(0)
        .astype(int)
    )

    hourly["관측날짜수"] = (
        hourly["관측날짜수"]
        .fillna(0)
        .astype(int)
    )

    hourly = hourly.reset_index()

    missing_hours = int(
        hourly["평균인구max"].isna().sum()
    )

    return (
        hourly,
        duplicate_rows,
        duplicate_groups,
        missing_hours,
        len(valid)
    )


# =====================================================
# 제목
# =====================================================

st.title("🕒 서울 장소별 시각별 혼잡도 기록")

st.write(
    """
    서울 주요 장소의 혼잡도 기록을 불러와
    장소별로 0시부터 23시까지 시간대별
    추정 인구 상한의 평균을 비교합니다.
    """
)


# =====================================================
# 새로고침 버튼
# =====================================================

col_refresh, col_space = st.columns([1, 5])

with col_refresh:

    if st.button("🔄 데이터 새로고침"):
        load_data.clear()
        st.rerun()


# =====================================================
# 데이터 불러오기
# =====================================================

try:

    with st.spinner("서울 혼잡도 기록을 불러오는 중입니다..."):

        raw_df = load_data()

except requests.exceptions.Timeout:

    st.error(
        "데이터를 불러오지 못했습니다.\n\n"
        "GitHub 서버의 응답 시간이 초과되었습니다. "
        "잠시 후 다시 시도해 주세요."
    )

    st.stop()

except requests.exceptions.HTTPError as e:

    st.error(
        "GitHub에서 CSV 파일을 가져오지 못했습니다.\n\n"
        f"HTTP 오류: {e}\n\n"
        "파일 주소가 올바른지, 파일이 공개되어 있는지 확인해 주세요."
    )

    st.stop()

except requests.exceptions.RequestException as e:

    st.error(
        "인터넷 연결 또는 GitHub 접속 중 오류가 발생했습니다.\n\n"
        f"오류 내용: {e}"
    )

    st.stop()

except pd.errors.EmptyDataError:

    st.error(
        "CSV 파일이 비어 있습니다. "
        "파일 내용을 확인해 주세요."
    )

    st.stop()

except pd.errors.ParserError as e:

    st.error(
        "CSV 파일을 표 형식으로 읽지 못했습니다.\n\n"
        f"오류 내용: {e}"
    )

    st.stop()

except UnicodeDecodeError:

    st.error(
        "CSV 파일의 문자 인코딩이 UTF-8이 아닙니다. "
        "파일 인코딩을 확인해 주세요."
    )

    st.stop()

except Exception as e:

    st.error(
        "데이터를 불러오는 중 예상하지 못한 오류가 발생했습니다.\n\n"
        f"오류 내용: {e}"
    )

    st.stop()


if raw_df.empty:

    st.warning("CSV 파일에 기록이 없습니다.")
    st.stop()


# =====================================================
# 자료형 변환
# =====================================================

df, conversion_errors, missing_values = (
    convert_data_types(raw_df)
)


# =====================================================
# 데이터 기본 정보
# =====================================================

st.subheader("① 데이터 기본 정보")

valid_dates = df["시각"].dropna()

if not valid_dates.empty:

    start_date = valid_dates.min().strftime("%Y-%m-%d")

    end_date = valid_dates.max().strftime("%Y-%m-%d")

else:

    start_date = "확인 불가"
    end_date = "확인 불가"


place_count = df.loc[
    df["코드"].notna()
    & df["코드"].ne(""),
    "코드"
].nunique()

total_rows = len(df)

m1, m2, m3, m4 = st.columns(4)

m1.metric(
    "기록 시작 날짜",
    start_date
)

m2.metric(
    "기록 마지막 날짜",
    end_date
)

m3.metric(
    "장소 수",
    f"{place_count:,}곳"
)

m4.metric(
    "전체 행 수",
    f"{total_rows:,}행"
)


# =====================================================
# 자료형 변환 결과
# =====================================================

st.subheader("② 자료형 변환 결과")

st.write(
    "시각은 날짜·시간 자료형으로, "
    "인구min과 인구max는 숫자 자료형으로 변환했습니다."
)

conversion_df = pd.DataFrame({
    "열 이름": [
        "시각",
        "인구min",
        "인구max"
    ],
    "변환 실패": [
        conversion_errors["시각"],
        conversion_errors["인구min"],
        conversion_errors["인구max"]
    ],
    "빈값": [
        missing_values["시각"],
        missing_values["인구min"],
        missing_values["인구max"]
    ]
})

st.dataframe(
    conversion_df,
    use_container_width=True,
    hide_index=True
)

st.caption(
    "변환 실패는 값이 비어 있지 않지만 "
    "해당 자료형으로 바꾸지 못한 경우입니다. "
    "빈값은 원래 데이터가 비어 있었던 경우입니다."
)

st.caption(
    f"코드 자료형: {df['코드'].dtype} "
    "(숫자 계산 없이 문자열로 유지)"
)


# =====================================================
# 장소 선택
# =====================================================

st.divider()

st.subheader("③ 분석할 장소 선택")

place_list = (
    df.loc[
        df["코드"].notna()
        & df["코드"].ne(""),
        ["코드", "지역명"]
    ]
    .drop_duplicates(subset=["코드"])
    .sort_values("지역명")
    .copy()
)

if place_list.empty:

    st.error("선택할 수 있는 장소가 없습니다.")
    st.stop()


place_options = {
    f"{row['지역명']} (코드: {row['코드']})": str(row["코드"])
    for _, row in place_list.iterrows()
}

selected_label = st.selectbox(
    "장소를 선택하세요.",
    options=list(place_options.keys())
)

selected_code = place_options[selected_label]

selected_name = place_list.loc[
    place_list["코드"] == selected_code,
    "지역명"
].iloc[0]


# =====================================================
# 선택 장소의 시간대별 평균 계산
# =====================================================

(
    hourly_df,
    duplicate_rows,
    duplicate_groups,
    missing_hours,
    valid_record_count
) = calculate_hourly_average(
    df,
    selected_code
)


st.divider()

st.subheader(
    f"④ {selected_name} - 시간대별 추정 인구 상한의 평균"
)


# =====================================================
# 중복 기록 안내
# =====================================================

st.markdown("**중복 기록 확인 및 처리 기준**")

if duplicate_rows > 0:

    st.info(
        f"""
        선택한 장소에서 동일한 시각에 수집된 중복 기록이
        {duplicate_rows:,}행 확인되었습니다.
        
        중복 관측 묶음은 {duplicate_groups:,}개입니다.

        **처리 기준:** 동일한 장소 코드와 동일한 수집 시각을
        하나의 관측으로 묶고, 해당 기록들의 인구max 평균을
        먼저 계산했습니다. 그 다음 시간대별 평균을 계산했습니다.

        따라서 같은 시각의 중복 기록이 여러 번 평균에
        반영되어 특정 시각의 비중이 커지는 것을 방지합니다.
        """
    )

else:

    st.success(
        "동일 장소·동일 시각의 중복 기록이 발견되지 않았습니다."
    )


# =====================================================
# 시간대별 막대그래프
# =====================================================

valid_hourly = hourly_df.dropna(
    subset=["평균인구max"]
)

if valid_hourly.empty:

    st.warning(
        "선택한 장소에는 평균을 계산할 수 있는 "
        "유효한 인구max 기록이 없습니다."
    )

else:

    fig = px.bar(
        hourly_df,
        x="시간",
        y="평균인구max",
        custom_data=[
            "기록수",
            "관측날짜수"
        ],
        title=(
            f"{selected_name} 시간대별 "
            "추정 인구 상한의 평균"
        ),
        labels={
            "시간": "시각",
            "평균인구max": "추정 인구 상한의 평균"
        }
    )

    fig.update_traces(
        hovertemplate=(
            "시각: %{x}시<br>"
            "추정 인구 상한의 평균: %{y:,.1f}명<br>"
            "기록 수: %{customdata[0]:,}건<br>"
            "서로 다른 관측 날짜 수: %{customdata[1]:,}일"
            "<extra></extra>"
        )
    )

    fig.update_layout(
        xaxis={
            "title": "시각",
            "tickmode": "linear",
            "dtick": 1
        },
        yaxis_title="추정 인구 상한의 평균",
        xaxis_title="시각",
        hovermode="closest",
        bargap=0.2
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# =====================================================
# 기록이 없는 시각 안내
# =====================================================

st.info(
    f"""
    0시부터 23시까지 총 24개 시각 중
    **기록이 없는 시각은 {missing_hours}개**입니다.

    기록이 없는 시각의 평균은 0으로 처리하지 않고
    결측값으로 유지했습니다. 따라서 해당 시간대에는
    그래프 막대가 표시되지 않습니다.
    """
)


# =====================================================
# 평균 계산 기준 안내
# =====================================================

st.markdown(
    """
    **평균 계산 시 유의사항**

    - 평균은 선택한 장소의 기록 중 시각과 인구max가
      정상적으로 변환된 기록만 사용해 계산했습니다.
    - 동일 장소·동일 시각의 중복 기록은 먼저 하나의 관측으로
      통합한 뒤 시간대별 평균을 계산했습니다.
    - 따라서 이 값은 원본 전체 기록이 아니라
      중복 처리와 결측·변환 실패 기록 제외 후 남아 있는
      유효한 기록만으로 계산한 평균입니다.
    - 관측 날짜 수는 해당 시각에 유효한 관측이 있었던
      서로 다른 날짜의 수입니다.
    """
)


# =====================================================
# 시간대별 통계 표
# =====================================================

with st.expander("시간대별 평균 및 기록 수 표 보기"):

    display_df = hourly_df.copy()

    display_df["시각"] = (
        display_df["시간"].astype(str) + "시"
    )

    display_df = display_df[
        [
            "시각",
            "평균인구max",
            "기록수",
            "관측날짜수"
        ]
    ].rename(columns={
        "평균인구max": "추정 인구 상한의 평균",
        "기록수": "기록 수",
        "관측날짜수": "서로 다른 관측 날짜 수"
    })

    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True
    )


# =====================================================
# 하단 안내
# =====================================================

st.divider()

st.caption(
    "데이터 출처: "
    "서울 혼잡도 기록 CSV "
    "| GitHub 저장소의 원본 데이터를 사용합니다."
)

st.caption(
    "데이터는 5분간 캐시됩니다. "
    "최신 파일을 불러오려면 데이터 새로고침 버튼을 이용하세요."
)
