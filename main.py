
import streamlit as st
import pandas as pd
import requests
import pydeck as pdk
import plotly.express as px
import numpy as np
import xml.etree.ElementTree as ET
import time
import os
from io import BytesIO


# =========================================================
# 기본 설정
# =========================================================

st.set_page_config(
    page_title="서울 실시간 도시데이터 대시보드",
    page_icon="🏙️",
    layout="wide"
)

CSV_URL = (
    "https://raw.githubusercontent.com/"
    "greatsong/modudata/main/data/seoul_area_all.csv"
)

API_URL = (
    "http://openapi.seoul.go.kr:8088/"
    "{}/xml/citydata/1/5/{}"
)

CACHE_SECONDS = 300
REQUEST_DELAY = 0.2

AGE_COLUMNS = {
    "0~10세": "PPLTN_RATE_0",
    "10대": "PPLTN_RATE_10",
    "20대": "PPLTN_RATE_20",
    "30대": "PPLTN_RATE_30",
    "40대": "PPLTN_RATE_40",
    "50대": "PPLTN_RATE_50",
    "60대": "PPLTN_RATE_60",
    "70대 이상": "PPLTN_RATE_70"
}


# =========================================================
# 공통 함수
# =========================================================

def to_number(value):

    if value is None:
        return None

    try:
        value = str(value).replace(",", "").replace("%", "").strip()

        if value in ["", "-", "None", "nan"]:
            return None

        return float(value)

    except (ValueError, TypeError):
        return None


def get_text(node, tag):

    found = node.find(".//" + tag)

    if found is None or found.text is None:
        return None

    return found.text.strip()


def find_column(df, candidates):

    normalized = {
        str(col).strip().lower().replace(" ", "").replace("_", ""): col
        for col in df.columns
    }

    for candidate in candidates:

        key = (
            candidate.strip()
            .lower()
            .replace(" ", "")
            .replace("_", "")
        )

        if key in normalized:
            return normalized[key]

    return None


# =========================================================
# 장소 목록 불러오기
# =========================================================

@st.cache_data(ttl=3600)
def load_area_list():

    response = requests.get(
        CSV_URL,
        timeout=30
    )

    response.raise_for_status()

    try:
        df = pd.read_csv(
            BytesIO(response.content),
            encoding="utf-8-sig",
            dtype=str
        )

    except UnicodeDecodeError:
        df = pd.read_csv(
            BytesIO(response.content),
            encoding="cp949",
            dtype=str
        )

    code_col = find_column(
        df,
        ["코드", "장소코드", "AREA_CD", "AREA_CODE", "CODE"]
    )

    name_col = find_column(
        df,
        ["지역명", "장소명", "AREA_NM", "AREA_NAME", "NAME"]
    )

    category_col = find_column(
        df,
        ["분류", "카테고리", "CATEGORY", "TYPE"]
    )

    lat_col = find_column(
        df,
        ["위도", "LAT", "LATITUDE"]
    )

    lon_col = find_column(
        df,
        ["경도", "LON", "LNG", "LONGITUDE"]
    )

    required = {
        "장소 코드": code_col,
        "지역명": name_col,
        "분류": category_col,
        "위도": lat_col,
        "경도": lon_col
    }

    missing = [
        name for name, col in required.items()
        if col is None
    ]

    if missing:

        raise ValueError(
            "CSV에서 다음 열을 찾을 수 없습니다: "
            + ", ".join(missing)
            + "\n현재 CSV 열: "
            + ", ".join(map(str, df.columns))
        )

    result = pd.DataFrame({
        "장소코드": df[code_col].astype(str).str.strip(),
        "지역명": df[name_col].astype(str).str.strip(),
        "분류": df[category_col].astype(str).str.strip(),
        "위도": pd.to_numeric(df[lat_col], errors="coerce"),
        "경도": pd.to_numeric(df[lon_col], errors="coerce")
    })

    result = result.dropna(
        subset=["위도", "경도"]
    )

    result = result[
        result["장소코드"].notna()
        & result["장소코드"].ne("")
        & result["장소코드"].ne("nan")
    ]

    result = result.drop_duplicates(
        subset=["장소코드"]
    )

    return result.reset_index(drop=True)


# =========================================================
# 서울 실시간 도시데이터 API
# =========================================================

def parse_api_response(xml_text, area_code):

    root = ET.fromstring(xml_text)

    result_node = root.find(".//RESULT")

    if result_node is not None:

        code = get_text(result_node, "CODE")
        message = get_text(result_node, "MESSAGE")

        if code and code != "INFO-000":

            raise ValueError(
                f"{code}: {message}"
            )

    live_node = root.find(".//LIVE_PPLTN_STTS")

    if live_node is None:

        raise ValueError(
            "실시간 인구 데이터가 응답에 없습니다."
        )

    data = {
        "장소코드": area_code,
        "지역명": get_text(live_node, "AREA_NM"),
        "혼잡도": get_text(live_node, "AREA_CONGEST_LVL"),
        "혼잡도설명": get_text(live_node, "AREA_CONGEST_MSG"),
        "인구min": to_number(
            get_text(live_node, "AREA_PPLTN_MIN")
        ),
        "인구max": to_number(
            get_text(live_node, "AREA_PPLTN_MAX")
        ),
        "비거주자비율": to_number(
            get_text(live_node, "NON_RESNT_PPLTN_RATE")
        ),
        "기준시각": get_text(live_node, "PPLTN_TIME")
    }

    for age_name, api_field in AGE_COLUMNS.items():

        data[age_name] = to_number(
            get_text(live_node, api_field)
        )

    age20 = data.get("20대")
    age30 = data.get("30대")

    if age20 is not None and age30 is not None:
        data["청년비율"] = age20 + age30
    else:
        data["청년비율"] = None

    age60 = data.get("60대")
    age70 = data.get("70대 이상")

    if age60 is not None and age70 is not None:
        data["60대이상비율"] = age60 + age70
    else:
        data["60대이상비율"] = None

    return data


def fetch_one_area(api_key, area_code):

    url = API_URL.format(
        api_key,
        area_code
    )

    response = requests.get(
        url,
        timeout=20
    )

    response.raise_for_status()

    return parse_api_response(
        response.text,
        area_code
    )


# =========================================================
# 전체 장소 데이터 조회
# =========================================================

@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def fetch_all_data(api_key, area_records):

    results = []
    failures = []

    progress = st.progress(0)
    status = st.empty()

    total = len(area_records)

    for index, area in enumerate(area_records):

        code = str(area["장소코드"])

        status.text(
            f"실시간 데이터 조회 중: "
            f"{index + 1}/{total} - {area['지역명']}"
        )

        try:

            result = fetch_one_area(
                api_key,
                code
            )

            result["지역명"] = (
                result.get("지역명")
                or area["지역명"]
            )

            result["분류"] = area["분류"]
            result["위도"] = area["위도"]
            result["경도"] = area["경도"]

            results.append(result)

        except Exception as e:

            failures.append({
                "지역명": area["지역명"],
                "장소코드": code,
                "오류": str(e)
            })

        progress.progress(
            (index + 1) / total
        )

        if index < total - 1:
            time.sleep(REQUEST_DELAY)

    status.empty()
    progress.empty()

    return (
        pd.DataFrame(results),
        pd.DataFrame(failures)
    )


# =========================================================
# 혼잡도 색상
# =========================================================

def congestion_color(level):

    level = str(level or "")

    if "여유" in level:
        return [46, 160, 90, 210]

    elif "보통" in level:
        return [235, 190, 55, 220]

    elif "약간 붐빔" in level:
        return [245, 135, 45, 230]

    elif "붐빔" in level:
        return [235, 65, 55, 240]

    return [130, 130, 130, 180]


def youth_color(value):

    if pd.isna(value):
        return [130, 130, 130, 180]

    if value < 15:
        return [60, 130, 210, 220]

    elif value < 25:
        return [70, 180, 170, 220]

    elif value < 35:
        return [240, 180, 55, 230]

    return [235, 85, 65, 240]


# =========================================================
# 지도 원 크기 계산
# =========================================================

def add_map_radius(df):

    """
    인구 최댓값에 따라 원 크기를 선형 비례시킨다.

    최소 인구 장소: 7픽셀
    최대 인구 장소: 38픽셀
    """

    map_data = df.copy()

    population = pd.to_numeric(
        map_data["인구max"],
        errors="coerce"
    )

    valid = population.dropna()

    if valid.empty:

        map_data["점크기"] = 12.0

        return map_data

    min_population = valid.min()
    max_population = valid.max()

    if max_population == min_population:

        map_data["점크기"] = 18.0

    else:

        map_data["점크기"] = (
            7
            + (
                (population - min_population)
                / (max_population - min_population)
            ) * 31
        )

    map_data["점크기"] = (
        map_data["점크기"]
        .fillna(7)
        .clip(7, 38)
    )

    return map_data


# =========================================================
# PyDeck 지도
# =========================================================

def make_map(df, color_column, tooltip):

    if df.empty:

        st.warning(
            "지도에 표시할 데이터가 없습니다."
        )

        return

    map_data = add_map_radius(df)

    map_data["위도"] = pd.to_numeric(
        map_data["위도"],
        errors="coerce"
    )

    map_data["경도"] = pd.to_numeric(
        map_data["경도"],
        errors="coerce"
    )

    map_data["점크기"] = pd.to_numeric(
        map_data["점크기"],
        errors="coerce"
    )

    map_data = map_data.dropna(
        subset=[
            "위도",
            "경도",
            "점크기"
        ]
    )

    map_data = map_data[
        map_data["위도"].between(37.0, 38.0)
        & map_data["경도"].between(126.0, 128.0)
    ].copy()

    if map_data.empty:

        st.warning(
            "유효한 위도·경도 데이터가 없어 "
            "지도를 표시할 수 없습니다."
        )

        return

    # 지도에 필요한 데이터만 전달
    records = []

    for _, row in map_data.iterrows():

        population = row.get("인구max")
        youth = row.get("청년비율")

        record = {
            "지역명": str(row.get("지역명", "")),
            "혼잡도": str(row.get("혼잡도", "정보 없음")),

            "인구최대": (
                f"{population:,.0f}명"
                if pd.notna(population)
                else "정보 없음"
            ),

            "청년비율표시": (
                f"{youth:.1f}%"
                if pd.notna(youth)
                else "정보 없음"
            ),

            "기준시각": str(
                row.get("기준시각", "")
            ),

            "위도": float(row["위도"]),
            "경도": float(row["경도"]),
            "점크기": float(row["점크기"]),
            "지도색": row[color_column]
        }

        records.append(record)

    view_state = pdk.ViewState(
        latitude=37.5665,
        longitude=126.9780,
        zoom=10.3,
        pitch=0
    )

    layer = pdk.Layer(
        "ScatterplotLayer",
        data=records,
        get_position=["경도", "위도"],
        get_radius="점크기",
        radius_units="pixels",
        get_fill_color="지도색",
        get_line_color=[40, 40, 40, 180],
        line_width_min_pixels=1,
        radius_min_pixels=7,
        radius_max_pixels=38,
        pickable=True,
        auto_highlight=True
    )

    deck = pdk.Deck(
        layers=[layer],
        initial_view_state=view_state,
        map_style=None,
        tooltip={
            "html": tooltip,
            "style": {
                "backgroundColor": "white",
                "color": "black",
                "fontSize": "12px",
                "padding": "10px"
            }
        }
    )

    st.caption(
        f"지도 표시 데이터: {len(records)}곳"
    )

    st.pydeck_chart(
        deck,
        use_container_width=True,
        height=600
    )

    # 원 크기 계산 확인용 표
    with st.expander("지도 원 크기 및 인구 데이터 확인"):

        size_check = map_data[
            [
                "지역명",
                "인구max",
                "점크기"
            ]
        ].copy()

        size_check = size_check.rename(
            columns={
                "지역명": "장소",
                "인구max": "실시간 인구 최댓값",
                "점크기": "지도 원 크기(px)"
            }
        )

        size_check = size_check.sort_values(
            "실시간 인구 최댓값",
            ascending=False
        )

        st.dataframe(
            size_check,
            use_container_width=True,
            hide_index=True
        )


# =========================================================
# 데이터 가공
# =========================================================

def prepare_data(df):

    if df.empty:
        return df

    df = df.copy()

    numeric_columns = [
        "인구min",
        "인구max",
        "청년비율",
        "60대이상비율",
        "비거주자비율"
    ] + list(AGE_COLUMNS.keys())

    for col in numeric_columns:

        if col in df.columns:

            df[col] = pd.to_numeric(
                df[col],
                errors="coerce"
            )

    df["지도색_혼잡"] = (
        df["혼잡도"].apply(congestion_color)
    )

    df["지도색_청년"] = (
        df["청년비율"].apply(youth_color)
    )

    return df


# =========================================================
# 화면 제목
# =========================================================

st.title(
    "🏙️ 서울 실시간 도시데이터 대시보드"
)

st.caption(
    "서울 주요 장소의 실시간 인구와 혼잡도, "
    "연령대별 인구 비율을 확인합니다."
)


# =========================================================
# API 키 확인
# =========================================================

try:

    API_KEY = st.secrets["SEOUL_KEY"]

except Exception:

    API_KEY = os.getenv("SEOUL_KEY")


if not API_KEY:

    st.error(
        "서울 실시간 도시데이터 API 키를 찾을 수 없습니다."
    )

    st.info(
        "Streamlit Cloud의 Settings → Secrets에 "
        "SEOUL_KEY를 등록해 주세요."
    )

    st.code(
        'SEOUL_KEY = "발급받은_API_키"'
    )

    st.stop()


# =========================================================
# 장소 목록 불러오기
# =========================================================

try:

    area_df = load_area_list()

except Exception as e:

    st.error(
        f"장소 목록을 불러오지 못했습니다: {e}"
    )

    st.stop()


# =========================================================
# 사이드바
# =========================================================

st.sidebar.header("🔎 조회 설정")

st.sidebar.write(
    f"조회 대상 장소: **{len(area_df)}곳**"
)

if st.sidebar.button("🔄 실시간 데이터 새로고침"):

    fetch_all_data.clear()

    st.rerun()


# =========================================================
# 실시간 데이터 조회
# =========================================================

with st.spinner(
    "서울 실시간 도시데이터를 조회하고 있습니다."
):

    try:

        live_df, failure_df = fetch_all_data(
            API_KEY,
            area_df.to_dict("records")
        )

    except Exception as e:

        st.error(
            f"데이터 조회 중 오류가 발생했습니다: {e}"
        )

        st.stop()


if live_df.empty:

    st.error(
        "실시간 데이터를 한 곳도 가져오지 못했습니다. "
        "API 키와 API 응답을 확인해 주세요."
    )

    if not failure_df.empty:

        st.dataframe(
            failure_df,
            use_container_width=True
        )

    st.stop()


live_df = prepare_data(live_df)


# =========================================================
# 조회 결과 요약
# =========================================================

success_count = len(live_df)
failure_count = len(failure_df)

col1, col2, col3 = st.columns(3)

col1.metric(
    "조회 대상",
    f"{len(area_df)}곳"
)

col2.metric(
    "조회 성공",
    f"{success_count}곳"
)

col3.metric(
    "조회 실패",
    f"{failure_count}곳"
)


if not failure_df.empty:

    with st.expander("⚠️ 조회에 실패한 장소 확인"):

        st.dataframe(
            failure_df,
            use_container_width=True,
            hide_index=True
        )


# =========================================================
# 기준 시각
# =========================================================

if "기준시각" in live_df.columns:

    times = (
        live_df["기준시각"]
        .dropna()
        .astype(str)
    )

    if not times.empty:

        st.caption(
            "API 응답 기준 시각: "
            + ", ".join(times.unique()[:5])
        )


# =========================================================
# 장소 분류 필터
# =========================================================

st.sidebar.subheader("장소 필터")

categories = sorted(
    live_df["분류"]
    .dropna()
    .astype(str)
    .unique()
    .tolist()
)

selected_categories = st.sidebar.multiselect(
    "장소 분류",
    categories,
    default=categories
)

filtered_df = live_df[
    live_df["분류"].astype(str).isin(
        selected_categories
    )
].copy()


if filtered_df.empty:

    st.warning(
        "선택한 분류에 해당하는 데이터가 없습니다."
    )

    st.stop()


# =========================================================
# 주요 지표
# =========================================================

st.subheader(
    "📊 서울 실시간 현황"
)

valid_population = (
    filtered_df["인구max"].dropna()
)

valid_youth = (
    filtered_df["청년비율"].dropna()
)

m1, m2, m3, m4 = st.columns(4)

m1.metric(
    "조회 장소",
    f"{len(filtered_df)}곳"
)

m2.metric(
    "실시간 인구 최댓값 합계",
    f"{valid_population.sum():,.0f}명"
    if not valid_population.empty
    else "정보 없음"
)

m3.metric(
    "평균 청년 비율",
    f"{valid_youth.mean():.1f}%"
    if not valid_youth.empty
    else "정보 없음"
)

m4.metric(
    "혼잡 장소",
    f"{filtered_df['혼잡도'].astype(str).str.contains('붐빔').sum()}곳"
)


# =========================================================
# 탭 구성
# =========================================================

tab1, tab2, tab3, tab4 = st.tabs([
    "🗺️ 실시간 혼잡도 지도",
    "🧑‍🎓 청년 비율 지도",
    "📊 연령대별 분석",
    "📋 전체 데이터"
])


# =========================================================
# 탭 1. 실시간 혼잡도 지도
# =========================================================

with tab1:

    st.subheader(
        "① 서울 실시간 장소별 혼잡도 지도"
    )

    st.markdown(
        """
        - 초록색: 여유
        - 노란색: 보통
        - 주황색: 약간 붐빔
        - 빨간색: 붐빔
        - **원의 크기: 실시간 인구 최댓값에 비례**
        """
    )

    make_map(
        filtered_df,
        "지도색_혼잡",
        """
        <b>{지역명}</b><br/>
        혼잡도: {혼잡도}<br/>
        실시간 인구 최댓값: {인구최대}<br/>
        기준 시각: {기준시각}
        """
    )


# =========================================================
# 탭 2. 청년 비율 지도
# =========================================================

with tab2:

    st.subheader(
        "② 서울 실시간 청년 비율 지도"
    )

    st.markdown(
        """
        청년 비율은 **20대와 30대 인구 비율의 합계**입니다.

        - 파란색: 청년 비율 낮음
        - 청록색: 청년 비율 중간
        - 노란색: 청년 비율 높음
        - 빨간색: 청년 비율 매우 높음
        - **원의 크기: 실시간 인구 최댓값에 비례**
        """
    )

    make_map(
        filtered_df,
        "지도색_청년",
        """
        <b>{지역명}</b><br/>
        청년 비율: {청년비율표시}<br/>
        실시간 인구 최댓값: {인구최대}<br/>
        혼잡도: {혼잡도}<br/>
        기준 시각: {기준시각}
        """
    )


# =========================================================
# 탭 3. 연령대별 분석
# =========================================================

with tab3:

    st.subheader(
        "③ 장소별 연령대 인구 비율"
    )

    age_cols = [
        col for col in AGE_COLUMNS.keys()
        if col in filtered_df.columns
    ]

    if not age_cols:

        st.warning(
            "연령대별 데이터가 없습니다."
        )

    else:

        selected_area = st.selectbox(
            "분석할 장소 선택",
            filtered_df["지역명"].tolist()
        )

        selected_row = filtered_df[
            filtered_df["지역명"] == selected_area
        ].iloc[0]

        age_data = pd.DataFrame({
            "연령대": age_cols,
            "비율": [
                selected_row[col]
                for col in age_cols
            ]
        })

        age_data = age_data.dropna(
            subset=["비율"]
        )

        if age_data.empty:

            st.warning(
                "선택한 장소의 연령대별 비율이 없습니다."
            )

        else:

            fig = px.bar(
                age_data,
                x="연령대",
                y="비율",
                text="비율",
                title=f"{selected_area} 연령대별 인구 비율",
                labels={
                    "연령대": "연령대",
                    "비율": "인구 비율(%)"
                }
            )

            fig.update_traces(
                texttemplate="%{text:.1f}%",
                textposition="outside"
            )

            fig.update_layout(
                yaxis_title="인구 비율(%)",
                xaxis_title="연령대",
                yaxis_range=[
                    0,
                    max(
                        100,
                        age_data["비율"].max() * 1.15
                    )
                ]
            )

            st.plotly_chart(
                fig,
                use_container_width=True
            )

            st.dataframe(
                age_data,
                use_container_width=True,
                hide_index=True
            )

    st.divider()

    st.subheader(
        "청년 비율 상위 10곳"
    )

    youth_top = filtered_df.dropna(
        subset=["청년비율"]
    ).sort_values(
        "청년비율",
        ascending=False
    ).head(10)

    if not youth_top.empty:

        fig = px.bar(
            youth_top.sort_values("청년비율"),
            x="청년비율",
            y="지역명",
            orientation="h",
            text="청년비율",
            title="청년 비율이 높은 장소 TOP 10",
            labels={
                "청년비율": "청년 비율(%)",
                "지역명": "장소"
            }
        )

        fig.update_traces(
            texttemplate="%{text:.1f}%",
            textposition="outside"
        )

        st.plotly_chart(
            fig,
            use_container_width=True
        )


# =========================================================
# 탭 4. 전체 데이터
# =========================================================

with tab4:

    st.subheader(
        "④ 서울 실시간 도시데이터"
    )

    display_columns = [
        "지역명",
        "분류",
        "혼잡도",
        "인구min",
        "인구max",
        "청년비율",
        "60대이상비율",
        "비거주자비율",
        "기준시각"
    ]

    display_columns = [
        col for col in display_columns
        if col in filtered_df.columns
    ]

    display_df = filtered_df[
        display_columns
    ].copy()

    display_df = display_df.rename(
        columns={
            "지역명": "장소",
            "분류": "분류",
            "혼잡도": "혼잡도",
            "인구min": "실시간 인구 최소",
            "인구max": "실시간 인구 최대",
            "청년비율": "청년 비율(%)",
            "60대이상비율": "60대 이상 비율(%)",
            "비거주자비율": "비거주자 비율(%)",
            "기준시각": "기준 시각"
        }
    )

    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True
    )

    csv_data = display_df.to_csv(
        index=False,
        encoding="utf-8-sig"
    )

    st.download_button(
        label="📥 데이터 CSV 다운로드",
        data=csv_data,
        file_name="seoul_realtime_citydata.csv",
        mime="text/csv"
    )


# =========================================================
# 하단 안내
# =========================================================

st.divider()

st.caption(
    "데이터 출처: 서울 열린데이터광장 실시간 도시데이터 API "
    "| 장소 목록: seoul_area_all.csv "
    "| 데이터는 API 응답 시점에 따라 달라질 수 있습니다."
)

st.caption(
    "실시간 데이터는 5분간 캐시되며, "
    "사이드바의 새로고침 버튼으로 다시 조회할 수 있습니다."
)
