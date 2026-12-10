

import streamlit as st
import pandas as pd
import requests
import pydeck as pdk
import xml.etree.ElementTree as ET
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import quote

import plotly.graph_objects as go
from plotly.subplots import make_subplots


# ==================================================
# 1. 기본 설정
# ==================================================

st.set_page_config(
    page_title="서울 실시간 혼잡도",
    page_icon="🏙️",
    layout="wide"
)

AREA_CSV_URL = (
    "https://raw.githubusercontent.com/greatsong/modudata/"
    "main/data/seoul_area_all.csv"
)

API_BASE_URL = "http://openapi.seoul.go.kr:8088"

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

AGE_FIELD_NAMES = list(AGE_COLUMNS.values())

AGE_LABELS = list(AGE_COLUMNS.keys())


# ==================================================
# 2. 공통 함수
# ==================================================

def find_column(df, candidates):
    """CSV에서 후보 열 이름과 일치하는 열을 찾는다."""
    normalized = {
        str(col).strip().upper(): col
        for col in df.columns
    }

    for candidate in candidates:
        key = candidate.strip().upper()

        if key in normalized:
            return normalized[key]

    return None


def to_number(value):
    """문자열을 숫자로 변환한다."""
    if value is None:
        return None

    value = str(value).strip()

    if value == "" or value.lower() in ["nan", "none"]:
        return None

    try:
        return float(value.replace(",", ""))
    except (ValueError, TypeError):
        return None


def get_text(node, tag):
    """XML 노드에서 텍스트를 안전하게 가져온다."""
    found = node.find(tag)

    if found is None or found.text is None:
        return None

    return found.text.strip()


def get_seoul_time():
    """현재 서울 시각을 문자열로 반환한다."""
    return datetime.now(
        ZoneInfo("Asia/Seoul")
    ).strftime("%Y-%m-%d %H:%M:%S")


# ==================================================
# 3. 장소 목록 CSV 불러오기
# ==================================================

@st.cache_data(ttl=3600)
def load_area_list():
    response = requests.get(
        AREA_CSV_URL,
        timeout=30
    )

    response.raise_for_status()

    from io import BytesIO

    areas = pd.read_csv(
        BytesIO(response.content),
        encoding="utf-8-sig",
        dtype=str
    )

    code_col = find_column(
        areas,
        ["코드", "AREA_CD", "AREA_CODE", "장소코드", "CODE"]
    )

    name_col = find_column(
        areas,
        ["지역명", "AREA_NM", "장소명", "NAME"]
    )

    category_col = find_column(
        areas,
        ["분류", "AREA_TYPE", "카테고리", "분류명", "CATEGORY"]
    )

    lat_col = find_column(
        areas,
        ["위도", "LAT", "LATITUDE"]
    )

    lon_col = find_column(
        areas,
        ["경도", "LNG", "LON", "LONGITUDE"]
    )

    required = {
        "코드": code_col,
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
            "장소 CSV에서 필요한 열을 찾지 못했습니다: "
            + ", ".join(missing)
            + "\n현재 CSV 열 이름: "
            + ", ".join(map(str, areas.columns))
        )

    result = pd.DataFrame({
        "코드": areas[code_col].astype("string").str.strip(),
        "지역명": areas[name_col].astype("string").str.strip(),
        "분류": areas[category_col].astype("string").str.strip(),
        "위도": pd.to_numeric(areas[lat_col], errors="coerce"),
        "경도": pd.to_numeric(areas[lon_col], errors="coerce")
    })

    result = result.dropna(
        subset=["코드", "지역명", "위도", "경도"]
    )

    result = result[
        result["코드"].astype(str).str.strip() != ""
    ]

    result = result.drop_duplicates(
        subset=["코드"],
        keep="first"
    )

    return result.reset_index(drop=True)


# ==================================================
# 4. 서울 실시간 도시데이터 API 조회
# ==================================================

def parse_api_response(xml_text, area):
    """장소 한 곳의 API XML 응답을 분석한다."""

    root = ET.fromstring(xml_text)

    result_code = root.findtext(".//RESULT/RESULT.CODE")

    if result_code and result_code != "INFO-000":
        message = root.findtext(".//RESULT/RESULT.MESSAGE")
        raise ValueError(
            f"API 응답 오류 {result_code}: {message}"
        )

    # 실시간 인구현황 노드 찾기
    live_node = root.find(
        ".//LIVE_PPLTN_STTS/LIVE_PPLTN_STTS"
    )

    if live_node is None:
        live_node = root.find(".//LIVE_PPLTN_STTS")

    if live_node is None:
        raise ValueError("실시간 인구현황 데이터가 없습니다.")

    data = {
        "코드": str(area["코드"]),
        "지역명": str(area["지역명"]),
        "분류": str(area["분류"]),
        "위도": float(area["위도"]),
        "경도": float(area["경도"])
    }

    # 혼잡도 및 인구 범위
    data["혼잡도"] = get_text(
        live_node, "AREA_CONGEST_LVL"
    )

    data["인구min"] = to_number(
        get_text(live_node, "AREA_PPLTN_MIN")
    )

    data["인구max"] = to_number(
        get_text(live_node, "AREA_PPLTN_MAX")
    )

    data["인구기준시각"] = get_text(
        live_node, "PPLTN_TIME"
    )

    data["비상주비율"] = to_number(
        get_text(live_node, "NON_RESNT_PPLTN_RATE")
    )

    # 연령대별 비율
    for age_label, field_name in AGE_COLUMNS.items():
        data[age_label] = to_number(
            get_text(live_node, field_name)
        )

    # 청년 비율: 20대 + 30대
    if (
        data["20대"] is not None
        and data["30대"] is not None
    ):
        data["청년 비율"] = (
            data["20대"] + data["30대"]
        )
    else:
        data["청년 비율"] = None

    # 60대 이상 비율: 60대 + 70대 이상
    if (
        data["60대"] is not None
        and data["70대 이상"] is not None
    ):
        data["60대 이상 비율"] = (
            data["60대"] + data["70대 이상"]
        )
    else:
        data["60대 이상 비율"] = None

    return data


@st.cache_data(ttl=300)
def fetch_all_data(api_key, area_records):
    """121곳을 순차적으로 조회하고 5분간 캐시한다."""

    results = []
    failures = []

    for index, area in enumerate(area_records):
        code = str(area["코드"]).strip()

        encoded_code = quote(code, safe="")

        url = (
            f"{API_BASE_URL}/{api_key}/xml/"
            f"citydata/1/5/{encoded_code}"
        )

        try:
            response = requests.get(
                url,
                timeout=20
            )

            response.raise_for_status()

            parsed = parse_api_response(
                response.text,
                area
            )

            results.append(parsed)

        except Exception as e:
            # 인증키나 전체 URL은 오류 메시지에 포함하지 않는다.
            failures.append({
                "지역명": str(area["지역명"]),
                "코드": code,
                "오류": str(e)[:200]
            })

        # API 서버에 요청이 몰리지 않도록 순차 호출
        if index < len(area_records) - 1:
            time.sleep(0.2)

    loaded_at = get_seoul_time()

    return (
        pd.DataFrame(results),
        failures,
        loaded_at
    )


# ==================================================
# 5. 지도용 데이터 가공
# ==================================================

def congestion_color(value):
    """혼잡도에 따른 지도 색상."""

    colors = {
        "여유": [46, 204, 113, 190],
        "보통": [241, 196, 15, 200],
        "약간 붐빔": [230, 126, 34, 210],
        "붐빔": [231, 76, 60, 220]
    }

    return colors.get(
        str(value).strip(),
        [130, 130, 130, 180]
    )


def youth_color(value):
    """청년 비율에 따른 초록-노랑-빨강 색상."""

    if pd.isna(value):
        return [150, 150, 150, 180]

    value = max(0, min(100, float(value)))

    if value <= 25:
        ratio = value / 25
        return [
            int(40 + 215 * ratio),
            180,
            70,
            210
        ]

    if value <= 50:
        ratio = (value - 25) / 25
        return [
            255,
            int(180 - 100 * ratio),
            50,
            210
        ]

    ratio = (value - 50) / 50

    return [
        255,
        int(80 - 50 * ratio),
        50,
        220
    ]


def add_map_radius(df):
    """인구 최댓값에 따라 점 크기를 계산한다."""

    result = df.copy()

    population = pd.to_numeric(
        result["인구max"],
        errors="coerce"
    )

    valid = population.dropna()

    if valid.empty:
        result["점크기"] = 8
        return result

    min_pop = valid.min()
    max_pop = valid.max()

    if max_pop == min_pop:
        result["점크기"] = 16
    else:
        result["점크기"] = (
            7
            + (
                (population - min_pop)
                / (max_pop - min_pop)
            ) * 21
        )

    result["점크기"] = (
        result["점크기"]
        .fillna(7)
        .clip(7, 28)
    )

    return result


def make_map(df, color_column, tooltip):
    """PyDeck 지도 생성."""

    if df.empty:
        st.warning("지도에 표시할 데이터가 없습니다.")
        return

    map_data = add_map_radius(df)

    view_state = pdk.ViewState(
        latitude=37.5665,
        longitude=126.9780,
        zoom=10.3,
        pitch=0
    )

    layer = pdk.Layer(
        "ScatterplotLayer",
        data=map_data,
        get_position="[경도, 위도]",
        get_radius="점크기",
        get_fill_color=color_column,
        get_line_color=[40, 40, 40, 180],
        line_width_min_pixels=1,
        radius_min_pixels=5,
        radius_max_pixels=28,
        pickable=True,
        auto_highlight=True
    )

    deck = pdk.Deck(
        layers=[layer],
        initial_view_state=view_state,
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

    st.pydeck_chart(
        deck,
        use_container_width=True
    )


# ==================================================
# 6. 화면 제목
# ==================================================

st.title("🏙️ 서울 실시간 혼잡도 대시보드")

st.write(
    "서울 주요 장소 121곳의 실시간 인구와 혼잡도, "
    "연령대별 인구 비율을 지도와 그래프로 확인합니다."
)

st.caption(
    "서울시 실시간 도시데이터 Open API를 이용합니다. "
    "데이터는 5분간 캐시됩니다."
)


# ==================================================
# 7. 인증키 확인
# ==================================================

try:
    SEOUL_KEY = st.secrets["SEOUL_KEY"]

except Exception:
    st.error(
        "서울시 API 인증키를 찾을 수 없습니다.\n\n"
        "Streamlit Cloud의 앱 설정에서 "
        "Settings → Secrets에 다음 내용을 입력해 주세요."
    )

    st.code(
        'SEOUL_KEY = "발급받은_서울시_API_인증키"'
    )

    st.stop()


# ==================================================
# 8. 장소 목록 불러오기
# ==================================================

try:
    with st.spinner("서울 장소 목록을 불러오는 중입니다..."):
        areas = load_area_list()

except requests.exceptions.RequestException:
    st.error(
        "장소 목록 CSV를 다운로드하지 못했습니다. "
        "GitHub 주소나 인터넷 연결을 확인해 주세요."
    )
    st.stop()

except Exception as e:
    st.error(f"장소 목록을 읽는 중 오류가 발생했습니다: {e}")
    st.stop()


# ==================================================
# 9. 실시간 API 조회
# ==================================================

st.subheader("실시간 데이터 조회")

col1, col2 = st.columns(2)

col1.metric(
    "조회 대상 장소",
    f"{len(areas):,}곳"
)

if st.button("🔄 실시간 데이터 새로고침"):
    fetch_all_data.clear()
    st.rerun()

try:
    with st.spinner(
        f"{len(areas)}곳의 실시간 데이터를 순차적으로 조회하고 있습니다..."
    ):
        live_df, failures, loaded_at = fetch_all_data(
            SEOUL_KEY,
            areas.to_dict("records")
        )

except Exception as e:
    st.error(f"실시간 데이터 조회 중 오류가 발생했습니다: {e}")
    st.stop()


success_count = len(live_df)
failure_count = len(failures)

col1.metric(
    "조회 성공",
    f"{success_count:,}곳"
)

col2.metric(
    "조회 실패",
    f"{failure_count:,}곳"
)

st.caption(
    f"데이터 불러온 시각: {loaded_at}"
)

if failure_count > 0:
    with st.expander("조회 실패 장소 및 오류 확인"):
        st.dataframe(
            pd.DataFrame(failures),
            use_container_width=True,
            hide_index=True
        )

if live_df.empty:
    st.error(
        "실시간 데이터를 가져온 장소가 없습니다. "
        "API 인증키, API 이용 상태, 장소 코드를 확인해 주세요."
    )
    st.stop()


# ==================================================
# 10. 연령대 비율 변환 실패 확인
# ==================================================

age_invalid_mask = live_df[
    AGE_LABELS
].isna().any(axis=1)

age_invalid_count = int(
    age_invalid_mask.sum()
)

youth_invalid_count = int(
    live_df["청년 비율"].isna().sum()
)

senior_invalid_count = int(
    live_df["60대 이상 비율"].isna().sum()
)

st.divider()
st.subheader("연령대별 비율 계산 결과")

age_col1, age_col2, age_col3 = st.columns(3)

age_col1.metric(
    "연령대 비율 변환이 불완전한 장소",
    f"{age_invalid_count:,}곳"
)

age_col2.metric(
    "청년 비율 산출 불가",
    f"{youth_invalid_count:,}곳"
)

age_col3.metric(
    "60대 이상 비율 산출 불가",
    f"{senior_invalid_count:,}곳"
)

st.caption(
    "연령대 비율 변환이 불완전한 장소는 0~10세부터 "
    "70대 이상까지 8개 연령대 중 하나라도 숫자로 변환되지 "
    "않은 장소입니다. 청년 비율은 20대와 30대 값이 모두 "
    "있을 때, 60대 이상 비율은 60대와 70대 이상 값이 "
    "모두 있을 때 계산합니다."
)


# ==================================================
# 11. 기본 실시간 현황
# ==================================================

st.divider()
st.subheader("현재 실시간 현황")

valid_population = live_df["인구max"].dropna()

if not valid_population.empty:
    total_max_population = valid_population.sum()
else:
    total_max_population = 0

congestion_counts = (
    live_df["혼잡도"]
    .fillna("정보 없음")
    .value_counts()
)

summary_col1, summary_col2, summary_col3 = st.columns(3)

summary_col1.metric(
    "실시간 조회 장소",
    f"{success_count:,}곳"
)

summary_col2.metric(
    "실시간 인구 최댓값 합계",
    f"{total_max_population:,.0f}명"
)

summary_col3.metric(
    "청년 비율 평균",
    (
        f"{live_df['청년 비율'].mean():.1f}%"
        if live_df["청년 비율"].notna().any()
        else "자료 없음"
    )
)

st.write("**혼잡도별 장소 수**")

st.dataframe(
    congestion_counts.rename("장소 수").reset_index().rename(
        columns={"index": "혼잡도"}
    ),
    use_container_width=True,
    hide_index=True
)


# ==================================================
# 12. 지도 표시 필터
# ==================================================

st.divider()
st.subheader("지도 표시 설정")

filter_col1, filter_col2 = st.columns(2)

with filter_col1:
    show_park = st.checkbox(
        "공원 표시",
        value=True
    )

with filter_col2:
    show_commerce = st.checkbox(
        "상권 표시",
        value=True
    )


def filter_map_data(data):
    result = data.copy()

    category = (
        result["분류"]
        .fillna("")
        .astype(str)
    )

    if not show_park:
        result = result[
            ~category.str.contains("공원", na=False)
        ]

    if not show_commerce:
        result = result[
            ~category.str.contains("상권", na=False)
        ]

    return result


map_df = filter_map_data(live_df)


# ==================================================
# 13. 혼잡도 지도
# ==================================================

st.divider()
st.subheader("① 서울 실시간 혼잡도 지도")

congestion_map = map_df.copy()

congestion_map["지도색"] = congestion_map[
    "혼잡도"
].apply(congestion_color)

congestion_tooltip = """
<b>{지역명}</b><br/>
분류: {분류}<br/>
혼잡도: {혼잡도}<br/>
실시간 인구: {인구min:,.0f} ~ {인구max:,.0f}명<br/>
비상주 인구 비율: {비상주비율}%<br/>
인구 기준 시각: {인구기준시각}
"""

make_map(
    congestion_map,
    "지도색",
    congestion_tooltip
)

st.caption(
    "점의 색은 혼잡도에 따라 표시되며, "
    "점의 크기는 실시간 인구 최댓값에 따라 달라집니다."
)


# ==================================================
# 14. 청년 비율 지도
# ==================================================

st.divider()
st.subheader("② 서울 실시간 청년 비율 지도")

youth_map = map_df.dropna(
    subset=["청년 비율"]
).copy()

youth_map["지도색"] = youth_map[
    "청년 비율"
].apply(youth_color)

youth_tooltip = """
<b>{지역명}</b><br/>
분류: {분류}<br/>
청년 비율(20대+30대): {청년 비율} %<br/>
실시간 인구: {인구min:,.0f} ~ {인구max:,.0f}명<br/>
인구 기준 시각: {인구기준시각}
"""

if youth_map.empty:
    st.warning(
        "청년 비율을 계산할 수 있는 장소가 없어 "
        "청년 비율 지도를 표시할 수 없습니다."
    )
else:
    make_map(
        youth_map,
        "지도색",
        youth_tooltip
    )

    st.caption(
        "점의 색은 청년 비율을 나타냅니다. "
        "초록색은 낮은 비율, 노란색은 중간 비율, "
        "빨간색은 높은 비율을 뜻합니다. "
        "점의 크기는 실시간 인구 최댓값에 따라 달라집니다."
    )


# ==================================================
# 15. 청년 비율 상위 6곳과 60대 이상 상위 6곳
# ==================================================

st.divider()
st.subheader("③ 청년층과 60대 이상 비율 비교")

st.write(
    "청년 비율이 높은 장소 6곳과 60대 이상 비율이 높은 "
    "장소 6곳을 각각 선정해 연령대별 인구 비율을 비교합니다."
)

youth_top6 = (
    live_df.dropna(subset=["청년 비율"])
    .sort_values(
        "청년 비율",
        ascending=False
    )
    .head(6)
    .copy()
)

senior_top6 = (
    live_df.dropna(subset=["60대 이상 비율"])
    .sort_values(
        "60대 이상 비율",
        ascending=False
    )
    .head(6)
    .copy()
)


# ==================================================
# 16. 상위 장소 목록
# ==================================================

rank_col1, rank_col2 = st.columns(2)

with rank_col1:
    st.markdown("**청년 비율 상위 6곳**")

    if not youth_top6.empty:
        youth_rank = youth_top6[
            ["지역명", "분류", "청년 비율"]
        ].copy()

        youth_rank.insert(
            0,
            "순위",
            range(1, len(youth_rank) + 1)
        )

        youth_rank["청년 비율"] = (
            youth_rank["청년 비율"].round(1)
        )

        st.dataframe(
            youth_rank,
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("청년 비율을 계산할 수 있는 장소가 없습니다.")

with rank_col2:
    st.markdown("**60대 이상 비율 상위 6곳**")

    if not senior_top6.empty:
        senior_rank = senior_top6[
            ["지역명", "분류", "60대 이상 비율"]
        ].copy()

        senior_rank.insert(
            0,
            "순위",
            range(1, len(senior_rank) + 1)
        )

        senior_rank["60대 이상 비율"] = (
            senior_rank["60대 이상 비율"].round(1)
        )

        st.dataframe(
            senior_rank,
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info(
            "60대 이상 비율을 계산할 수 있는 장소가 없습니다."
        )


# ==================================================
# 17. 연령대별 누적 막대그래프
# ==================================================

def make_age_chart(youth_data, senior_data, loaded_at):
    """두 집단의 연령대별 비율 누적 막대그래프."""

    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=(
            "청년 비율 상위 6곳",
            "60대 이상 비율 상위 6곳"
        ),
        horizontal_spacing=0.12
    )

    age_colors = [
        "#B7D7E8",
        "#87BBA2",
        "#4C956C",
        "#F4D35E",
        "#EE964B",
        "#F95738",
        "#9B5DE5",
        "#5A189A"
    ]

    for index, age_label in enumerate(AGE_LABELS):
        field_values_youth = youth_data[age_label].tolist()
        field_values_senior = senior_data[age_label].tolist()

        youth_custom = youth_data[
            AGE_LABELS
        ].to_numpy()

        senior_custom = senior_data[
            AGE_LABELS
        ].to_numpy()

        youth_names = youth_data[
            "지역명"
        ].tolist()

        senior_names = senior_data[
            "지역명"
        ].tolist()

        # 청년 비율 상위 6곳
        if not youth_data.empty:
            fig.add_trace(
                go.Bar(
                    name=age_label,
                    x=youth_names,
                    y=field_values_youth,
                    marker_color=age_colors[index],
                    customdata=youth_custom,
                    legendgroup=age_label,
                    showlegend=True,
                    hovertemplate=(
                        "<b>%{x}</b><br>"
                        "0~10세: %{customdata[0]:.1f}%<br>"
                        "10대: %{customdata[1]:.1f}%<br>"
                        "20대: %{customdata[2]:.1f}%<br>"
                        "30대: %{customdata[3]:.1f}%<br>"
                        "40대: %{customdata[4]:.1f}%<br>"
                        "50대: %{customdata[5]:.1f}%<br>"
                        "60대: %{customdata[6]:.1f}%<br>"
                        "70대 이상: %{customdata[7]:.1f}%"
                        "<extra></extra>"
                    )
                ),
                row=1,
                col=1
            )

        # 60대 이상 비율 상위 6곳
        if not senior_data.empty:
            fig.add_trace(
                go.Bar(
                    name=age_label,
                    x=senior_names,
                    y=field_values_senior,
                    marker_color=age_colors[index],
                    customdata=senior_custom,
                    legendgroup=age_label,
                    showlegend=False,
                    hovertemplate=(
                        "<b>%{x}</b><br>"
                        "0~10세: %{customdata[0]:.1f}%<br>"
                        "10대: %{customdata[1]:.1f}%<br>"
                        "20대: %{customdata[2]:.1f}%<br>"
                        "30대: %{customdata[3]:.1f}%<br>"
                        "40대: %{customdata[4]:.1f}%<br>"
                        "50대: %{customdata[5]:.1f}%<br>"
                        "60대: %{customdata[6]:.1f}%<br>"
                        "70대 이상: %{customdata[7]:.1f}%"
                        "<extra></extra>"
                    )
                ),
                row=1,
                col=2
            )

    fig.update_layout(
        title=(
            "서울 주요 장소 연령대별 인구 비율 누적 비교"
            f"<br><sup>데이터 불러온 시각: {loaded_at}</sup>"
        ),
        barmode="stack",
        height=650,
        hovermode="closest",
        legend_title="연령대",
        margin=dict(
            l=40,
            r=30,
            t=110,
            b=150
        )
    )

    fig.update_xaxes(
        title_text="지역명",
        tickangle=-45
    )

    fig.update_yaxes(
        title_text="연령대별 비율(%)",
        rangemode="tozero"
    )

    return fig


if not youth_top6.empty or not senior_top6.empty:
    age_fig = make_age_chart(
        youth_top6,
        senior_top6,
        loaded_at
    )

    st.plotly_chart(
        age_fig,
        use_container_width=True
    )

    st.caption(
        "각 막대는 해당 장소의 연령대별 인구 비율을 누적해 "
        "표시합니다. 마우스를 올리면 지역명과 8개 연령대의 "
        "비율을 확인할 수 있습니다. 숫자로 변환되지 않은 "
        "연령대 값은 임의로 0으로 바꾸지 않습니다."
    )

else:
    st.warning(
        "상위 장소를 선정할 수 있는 연령대 비율 데이터가 없습니다."
    )


# ==================================================
# 18. 전체 장소 데이터 표
# ==================================================

st.divider()
st.subheader("④ 전체 장소 실시간 데이터")

display_columns = [
    "지역명",
    "분류",
    "혼잡도",
    "인구min",
    "인구max",
    "청년 비율",
    "60대 이상 비율",
    "인구기준시각"
]

display_df = live_df[
    display_columns
].copy()

display_df = display_df.rename(
    columns={
        "인구min": "실시간 인구 최소",
        "인구max": "실시간 인구 최대",
        "청년 비율": "청년 비율(%)",
        "60대 이상 비율": "60대 이상 비율(%)",
        "인구기준시각": "인구 기준 시각"
    }
)

st.dataframe(
    display_df,
    use_container_width=True,
    hide_index=True
)


# ==================================================
# 19. 데이터 다운로드
# ==================================================

st.divider()
st.subheader("⑤ 데이터 다운로드")

csv_data = live_df.to_csv(
    index=False,
    encoding="utf-8-sig"
)

st.download_button(
    label="📥 실시간 데이터 CSV 다운로드",
    data=csv_data,
    file_name="seoul_realtime_congestion.csv",
    mime="text/csv"
)

st.caption(
    f"마지막 데이터 조회 완료 시각: {loaded_at} | "
    f"조회 성공 {success_count}곳 / 실패 {failure_count}곳"
)
