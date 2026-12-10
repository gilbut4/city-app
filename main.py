
import streamlit as st
import pandas as pd
import requests
import pydeck as pdk
import xml.etree.ElementTree as ET
import time
import math
from datetime import datetime
from io import StringIO

# ==========================================
# 기본 설정
# ==========================================

st.set_page_config(
    page_title="서울 실시간 도시 혼잡도",
    page_icon="🏙️",
    layout="wide"
)

CSV_URL = (
    "https://raw.githubusercontent.com/"
    "greatsong/modudata/main/data/seoul_area_all.csv"
)

API_BASE = "http://openapi.seoul.go.kr:8088"

REQUEST_INTERVAL = 0.2

st.title("🏙️ 서울 실시간 도시 혼잡도")
st.caption("서울시 실시간 도시데이터 API 기반 121개 주요 장소 모니터링")

# ==========================================
# 혼잡도 색상
# ==========================================

CONGESTION_COLORS = {
    "여유": [34, 197, 94, 210],
    "보통": [234, 179, 8, 210],
    "약간 붐빔": [249, 115, 22, 220],
    "붐빔": [220, 38, 38, 230],
}

UNKNOWN_COLOR = [130, 130, 130, 180]


# ==========================================
# CSV 컬럼 자동 인식
# ==========================================

def find_column(df, candidates):
    for col in df.columns:
        normalized = str(col).strip().upper()

        for candidate in candidates:
            if normalized == candidate.upper():
                return col

    return None


@st.cache_data(ttl=3600)
def load_area_list():

    response = requests.get(
        CSV_URL,
        timeout=20
    )

    response.raise_for_status()

    content = response.content

    try:
        df = pd.read_csv(
            StringIO(content.decode("utf-8-sig"))
        )
    except UnicodeDecodeError:
        df = pd.read_csv(
            StringIO(content.decode("cp949"))
        )

    df.columns = [
        str(c).strip() for c in df.columns
    ]

    code_col = find_column(
        df,
        ["AREA_CD", "CODE", "AREA_CODE", "장소코드", "코드"]
    )

    name_col = find_column(
        df,
        ["AREA_NM", "NAME", "AREA_NAME", "지역명", "장소명"]
    )

    category_col = find_column(
        df,
        ["CATEGORY", "AREA_TYPE", "TYPE", "분류", "장소분류"]
    )

    lat_col = find_column(
        df,
        ["LAT", "LATITUDE", "위도"]
    )

    lon_col = find_column(
        df,
        ["LNG", "LON", "LONGITUDE", "경도"]
    )

    missing = []

    for label, col in [
        ("장소 코드", code_col),
        ("지역명", name_col),
        ("분류", category_col),
        ("위도", lat_col),
        ("경도", lon_col),
    ]:
        if col is None:
            missing.append(label)

    if missing:
        raise ValueError(
            "CSV에서 다음 열을 찾을 수 없습니다: "
            + ", ".join(missing)
            + "\n실제 CSV 열 이름: "
            + ", ".join(df.columns.astype(str))
        )

    df = df.rename(
        columns={
            code_col: "AREA_CD",
            name_col: "AREA_NM",
            category_col: "CATEGORY",
            lat_col: "LAT",
            lon_col: "LON",
        }
    )

    df["AREA_CD"] = df["AREA_CD"].astype(str).str.strip()
    df["AREA_NM"] = df["AREA_NM"].astype(str).str.strip()
    df["CATEGORY"] = df["CATEGORY"].astype(str).str.strip()

    df["LAT"] = pd.to_numeric(
        df["LAT"], errors="coerce"
    )

    df["LON"] = pd.to_numeric(
        df["LON"], errors="coerce"
    )

    df = df.dropna(
        subset=["AREA_CD", "LAT", "LON"]
    )

    df = df[
        (df["AREA_CD"] != "")
        & (df["AREA_CD"].str.lower() != "nan")
        & (df["LAT"].between(33, 39))
        & (df["LON"].between(124, 132))
    ]

    return df.reset_index(drop=True)


# ==========================================
# XML 데이터 추출
# ==========================================

def get_text(element, tag):

    if element is None:
        return None

    found = element.find(tag)

    if found is None or found.text is None:
        return None

    value = found.text.strip()

    return value if value else None


def parse_api_response(xml_text):

    try:
        root = ET.fromstring(xml_text)

        result_code = get_text(
            root.find("RESULT"),
            "RESULT.CODE"
        )

        if result_code != "INFO-000":
            return None

        citydata = root.find("CITYDATA")

        if citydata is None:
            return None

        live_container = citydata.find(
            "LIVE_PPLTN_STTS"
        )

        if live_container is None:
            return None

        live = None

        for element in live_container.iter(
            "LIVE_PPLTN_STTS"
        ):
            if get_text(element, "AREA_CONGEST_LVL") is not None:
                live = element
                break

        if live is None:
            return None

        return {
            "API_AREA_NM": get_text(
                citydata, "AREA_NM"
            ),

            "AREA_CONGEST_LVL": get_text(
                live, "AREA_CONGEST_LVL"
            ),

            "AREA_PPLTN_MIN": get_text(
                live, "AREA_PPLTN_MIN"
            ),

            "AREA_PPLTN_MAX": get_text(
                live, "AREA_PPLTN_MAX"
            ),

            "NON_RESNT_PPLTN_RATE": get_text(
                live, "NON_RESNT_PPLTN_RATE"
            ),

            "PPLTN_TIME": get_text(
                live, "PPLTN_TIME"
            ),
        }

    except ET.ParseError:
        return None

    except Exception:
        return None


# ==========================================
# 서울시 API 조회
# ==========================================

@st.cache_data(ttl=300, show_spinner=False)
def fetch_all_data(api_key):

    areas = load_area_list()

    results = []
    failures = []

    total = len(areas)

    progress = st.progress(0)

    status = st.empty()

    for index, area in areas.iterrows():

        code = str(area["AREA_CD"]).strip()

        url = (
            f"{API_BASE}/{api_key}"
            f"/xml/citydata/1/5/{code}"
        )

        success = False

        try:

            response = requests.get(
                url,
                timeout=15
            )

            if response.status_code == 200:

                data = parse_api_response(
                    response.text
                )

                if data is not None:

                    # 인구 데이터가 없는 경우 실패로 처리
                    if (
                        data["AREA_PPLTN_MIN"] is not None
                        and data["AREA_PPLTN_MAX"] is not None
                    ):

                        data["AREA_PPLTN_MIN"] = pd.to_numeric(
                            data["AREA_PPLTN_MIN"],
                            errors="coerce"
                        )

                        data["AREA_PPLTN_MAX"] = pd.to_numeric(
                            data["AREA_PPLTN_MAX"],
                            errors="coerce"
                        )

                        data["NON_RESNT_PPLTN_RATE"] = pd.to_numeric(
                            data["NON_RESNT_PPLTN_RATE"],
                            errors="coerce"
                        )

                        if (
                            pd.notna(data["AREA_PPLTN_MIN"])
                            and pd.notna(data["AREA_PPLTN_MAX"])
                        ):

                            record = {
                                "AREA_CD": code,
                                "AREA_NM": area["AREA_NM"],
                                "CATEGORY": area["CATEGORY"],
                                "LAT": area["LAT"],
                                "LON": area["LON"],
                                "AREA_CONGEST_LVL":
                                    data["AREA_CONGEST_LVL"],
                                "AREA_PPLTN_MIN":
                                    data["AREA_PPLTN_MIN"],
                                "AREA_PPLTN_MAX":
                                    data["AREA_PPLTN_MAX"],
                                "NON_RESNT_PPLTN_RATE":
                                    data["NON_RESNT_PPLTN_RATE"],
                                "PPLTN_TIME":
                                    data["PPLTN_TIME"],
                            }

                            results.append(record)
                            success = True

        except requests.RequestException:
            # 예외 메시지에는 인증키가 포함된 URL이
            # 들어갈 수 있으므로 화면이나 로그에 출력하지 않음
            pass

        except Exception:
            pass

        if not success:
            failures.append({
                "AREA_CD": code,
                "AREA_NM": area["AREA_NM"],
                "CATEGORY": area["CATEGORY"],
            })

        progress.progress(
            (index + 1) / total
        )

        status.text(
            f"조회 중: {index + 1}/{total} "
            f"({area['AREA_NM']})"
        )

        # 요청 사이 간격
        if index < total - 1:
            time.sleep(REQUEST_INTERVAL)

    progress.empty()
    status.empty()

    result_df = pd.DataFrame(results)
    failure_df = pd.DataFrame(failures)

    loaded_at = datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    return result_df, failure_df, loaded_at, total


# ==========================================
# 인증키 확인
# ==========================================

try:
    API_KEY = st.secrets["SEOUL_KEY"]

except Exception:

    st.error(
        "서울시 API 인증키가 등록되어 있지 않습니다."
    )

    st.markdown(
        """
        ### 🔑 인증키 등록 방법

        1. Streamlit Community Cloud에 접속합니다.
        2. 해당 앱의 **Manage app**을 클릭합니다.
        3. **Settings → Secrets** 메뉴로 이동합니다.
        4. 아래 내용을 입력합니다.

        ```toml
        SEOUL_KEY = "발급받은_서울시_API_인증키"
        ```

        5. Save를 누르고 앱을 다시 실행합니다.

        인증키는 코드에 직접 입력하지 마세요.
        """
    )

    st.stop()


if not str(API_KEY).strip():

    st.error(
        "SEOUL_KEY가 비어 있습니다. "
        "Streamlit Secrets에 올바른 인증키를 등록하세요."
    )

    st.stop()


# ==========================================
# 데이터 불러오기
# ==========================================

try:

    areas = load_area_list()

except Exception:

    st.error(
        "장소 목록 CSV 파일을 불러오지 못했습니다. "
        "GitHub 파일 주소와 CSV 열 이름을 확인하세요."
    )

    st.stop()


if len(areas) != 121:

    st.warning(
        f"CSV에서 확인된 장소는 {len(areas)}곳입니다. "
        "요청한 121곳과 다릅니다. "
        "CSV 파일 내용을 확인해 주세요."
    )


if "loaded_data" not in st.session_state:

    st.session_state.loaded_data = None


# 강제 새로고침 버튼
col1, col2 = st.columns([1, 4])

with col1:

    refresh = st.button(
        "🔄 데이터 새로고침",
        use_container_width=True
    )

if refresh:

    fetch_all_data.clear()

    st.session_state.loaded_data = None


if st.session_state.loaded_data is None:

    with st.spinner(
        "서울시 121개 장소의 실시간 데이터를 조회하고 있습니다. "
        "잠시 기다려 주세요."
    ):

        try:

            data = fetch_all_data(API_KEY)

            st.session_state.loaded_data = data

        except Exception:

            st.error(
                "데이터 조회 중 오류가 발생했습니다. "
                "API 인증키, 네트워크 및 CSV 파일을 확인하세요."
            )

            st.stop()


result_df, failure_df, loaded_at, total_count = (
    st.session_state.loaded_data
)


# ==========================================
# 조회 결과 요약
# ==========================================

success_count = len(result_df)
failure_count = len(failure_df)

with col2:

    st.caption(
        f"마지막 데이터 조회: {loaded_at}"
    )


m1, m2, m3 = st.columns(3)

m1.metric(
    "전체 조회 장소",
    f"{total_count}곳"
)

m2.metric(
    "조회 성공",
    f"{success_count}곳"
)

m3.metric(
    "조회 실패",
    f"{failure_count}곳"
)

st.divider()


# ==========================================
# 실패 장소 안내
# ==========================================

if failure_count > 0:

    with st.expander(
        f"⚠️ 조회 실패 장소 확인 ({failure_count}곳)"
    ):

        st.dataframe(
            failure_df,
            use_container_width=True,
            hide_index=True
        )

        st.caption(
            "조회 실패 장소는 지도에서 제외하며 "
            "인구 0명으로 계산하지 않습니다."
        )


# ==========================================
# 분류 체크박스
# ==========================================

st.subheader("📌 장소 분류 선택")

category_values = (
    areas["CATEGORY"]
    .dropna()
    .astype(str)
    .unique()
    .tolist()
)

park_categories = [
    c for c in category_values if "공원" in c
]

commerce_categories = [
    c for c in category_values if "상권" in c
]

other_categories = [
    c for c in category_values
    if c not in park_categories
    and c not in commerce_categories
]

c1, c2, c3 = st.columns(3)

with c1:

    show_park = st.checkbox(
        "🌳 공원",
        value=True
    )

with c2:

    show_commerce = st.checkbox(
        "🏬 상권",
        value=True
    )

with c3:

    show_other = st.checkbox(
        "기타 분류",
        value=True
    )


selected_categories = []

if show_park:
    selected_categories += park_categories

if show_commerce:
    selected_categories += commerce_categories

if show_other:
    selected_categories += other_categories


# ==========================================
# 지도 데이터 준비
# ==========================================

map_df = result_df.copy()

if not map_df.empty:

    map_df = map_df[
        map_df["CATEGORY"].isin(
            selected_categories
        )
    ].copy()

    # 실시간 인구 최댓값에 따른 점 크기
    max_population = max(
        float(map_df["AREA_PPLTN_MAX"].max())
        if not map_df.empty else 1,
        1
    )

    def calculate_radius(value):

        ratio = math.sqrt(
            max(float(value), 0) / max_population
        )

        return 6 + 22 * ratio

    map_df["RADIUS"] = map_df[
        "AREA_PPLTN_MAX"
    ].apply(calculate_radius)

    # 혼잡도별 색상
    def get_color(level):

        return CONGESTION_COLORS.get(
            str(level).strip(),
            UNKNOWN_COLOR
        )

    map_df["COLOR"] = map_df[
        "AREA_CONGEST_LVL"
    ].apply(get_color)

    # 숫자 표시
    def format_number(value):

        if pd.isna(value):
            return "확인할 수 없음"

        return f"{int(value):,}명"

    def format_percent(value):

        if pd.isna(value):
            return "확인할 수 없음"

        return f"{value:.1f}%"


    map_df["POPULATION_RANGE"] = map_df.apply(
        lambda row:
        f"{format_number(row['AREA_PPLTN_MIN'])} ~ "
        f"{format_number(row['AREA_PPLTN_MAX'])}",
        axis=1
    )

    map_df["NON_RESIDENT"] = map_df[
        "NON_RESNT_PPLTN_RATE"
    ].apply(format_percent)

    map_df["DATA_TIME"] = map_df[
        "PPLTN_TIME"
    ].fillna("확인할 수 없음")

    # pydeck에서 사용할 데이터
    map_data = map_df[
        [
            "AREA_NM",
            "CATEGORY",
            "AREA_CONGEST_LVL",
            "POPULATION_RANGE",
            "NON_RESIDENT",
            "DATA_TIME",
            "LAT",
            "LON",
            "RADIUS",
            "COLOR",
        ]
    ].copy()

    map_data = map_data.rename(
        columns={
            "LAT": "latitude",
            "LON": "longitude",
        }
    )

else:

    map_data = pd.DataFrame()


# ==========================================
# 지도 표시
# ==========================================

st.subheader("🗺️ 서울 실시간 혼잡도 지도")

if map_data.empty:

    st.warning(
        "선택한 분류에 표시할 수 있는 장소가 없습니다."
    )

else:

    layer = pdk.Layer(
        "ScatterplotLayer",

        data=map_data,

        get_position=[
            "longitude",
            "latitude"
        ],

        get_radius="RADIUS",

        get_fill_color="COLOR",

        get_line_color=[255, 255, 255, 220],

        line_width_min_pixels=1,

        stroked=True,

        filled=True,

        pickable=True,

        auto_highlight=True,

        radius_units="pixels",
    )

    view_state = pdk.ViewState(
        latitude=37.5665,
        longitude=126.9780,
        zoom=10.5,
        pitch=0,
        bearing=0
    )

    tooltip = {
        "html": """
        <div style="
            background-color: #20252d;
            color: white;
            padding: 12px;
            border-radius: 8px;
            min-width: 220px;
        ">

        <b style="font-size:16px;">
        {AREA_NM}
        </b>

        <hr>

        분류: {CATEGORY}<br>
        혼잡도: <b>{AREA_CONGEST_LVL}</b><br>
        실시간 인구: {POPULATION_RANGE}<br>
        비상주 인구 비율: {NON_RESIDENT}<br>

        <hr>

        <span style="color:#cccccc;">
        인구 데이터 기준 시각: {DATA_TIME}
        </span>

        </div>
        """,

        "style": {
            "backgroundColor": "transparent",
            "color": "white",
        }
    }

    deck = pdk.Deck(
        layers=[layer],
        initial_view_state=view_state,
        tooltip=tooltip,
        map_style="light"
    )

    st.pydeck_chart(
        deck,
        use_container_width=True,
        height=650
    )


# ==========================================
# 혼잡도 범례
# ==========================================

st.markdown("### 혼잡도 색상 범례")

legend_cols = st.columns(4)

legend_items = [
    ("여유", "#22c55e"),
    ("보통", "#eab308"),
    ("약간 붐빔", "#f97316"),
    ("붐빔", "#dc2626"),
]

for col, (label, color) in zip(
    legend_cols,
    legend_items
):

    with col:

        st.markdown(
            f"""
            <div style="
                display:flex;
                align-items:center;
                gap:8px;
            ">
                <div style="
                    width:16px;
                    height:16px;
                    border-radius:50%;
                    background:{color};
                "></div>
                <b>{label}</b>
            </div>
            """,
            unsafe_allow_html=True
        )


# ==========================================
# 데이터 표
# ==========================================

st.divider()

st.subheader("📊 실시간 장소별 데이터")

if not map_df.empty:

    display_df = map_df[
        [
            "AREA_NM",
            "CATEGORY",
            "AREA_CONGEST_LVL",
            "AREA_PPLTN_MIN",
            "AREA_PPLTN_MAX",
            "NON_RESNT_PPLTN_RATE",
            "PPLTN_TIME",
        ]
    ].copy()

    display_df.columns = [
        "지역명",
        "분류",
        "혼잡도",
        "인구 최소",
        "인구 최대",
        "비상주 인구 비율",
        "인구 기준 시각",
    ]

    display_df["인구 최소"] = (
        display_df["인구 최소"].map(
            lambda x: f"{int(x):,}명"
            if pd.notna(x) else "확인할 수 없음"
        )
    )

    display_df["인구 최대"] = (
        display_df["인구 최대"].map(
            lambda x: f"{int(x):,}명"
            if pd.notna(x) else "확인할 수 없음"
        )
    )

    display_df["비상주 인구 비율"] = (
        display_df["비상주 인구 비율"].map(
            lambda x: f"{x:.1f}%"
            if pd.notna(x) else "확인할 수 없음"
        )
    )

    display_df["인구 기준 시각"] = (
        display_df["인구 기준 시각"].fillna(
            "확인할 수 없음"
        )
    )

    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True
    )

else:

    st.info(
        "표시할 데이터가 없습니다."
    )


# ==========================================
# 하단 정보
# ==========================================

st.divider()

st.caption(
    "데이터 출처: 서울특별시 실시간 도시데이터 Open API"
)

st.caption(
    "장소 목록: greatsong/modudata GitHub CSV"
)

st.caption(
    "조회 결과는 5분간 캐싱됩니다. "
    "새로운 데이터를 확인하려면 데이터 새로고침 버튼을 누르세요."
)
