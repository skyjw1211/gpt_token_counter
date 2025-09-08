import io
from datetime import datetime

import pandas as pd
import streamlit as st
import tiktoken


# -----------------------------
# Helpers
# -----------------------------
ENCODING_PRESETS = {
    # 권장: GPT-4o/4.1 계열 (긴 컨텍스트)
    "o200k_base (GPT-4.1/4o 계열)": "o200k_base",
    # 일반적으로 가장 많이 쓰이는 토크나이저
    "cl100k_base (GPT-4/3.5-turbo 등)": "cl100k_base",
    # 구 모델/코덱
    "p50k_base (GPT-3 계열 일부)": "p50k_base",
    "r50k_base (GPT-2 계열)": "r50k_base",
}

def get_encoding(encoding_name: str):
    try:
        return tiktoken.get_encoding(encoding_name)
    except Exception:
        # 일부 모델은 encoding_for_model로만 대응되는 경우가 있으니 fallback
        return tiktoken.get_encoding("cl100k_base")

def safe_str(x):
    if pd.isna(x):
        return ""
    return str(x)

def join_columns(row, columns, sep):
    return sep.join([safe_str(row[c]) for c in columns]) if columns else ""

def count_tokens(text: str, enc) -> int:
    if not text:
        return 0
    try:
        return len(enc.encode(text))
    except Exception:
        # 에러가 나도 공백 기준 fallback
        return len(text.split())


# -----------------------------
# UI
# -----------------------------
st.set_page_config(page_title="엑셀 토큰 계산기", layout="wide")
st.title("엑셀 토큰 계산기 (tiktoken)")

with st.sidebar:
    st.header("1) 파일 업로드")
    uploaded = st.file_uploader("엑셀 파일(.xlsx)을 업로드하세요", type=["xlsx"])

    st.header("2) 토크나이저 선택")
    enc_label = st.selectbox("Encoding", list(ENCODING_PRESETS.keys()), index=0)
    enc = get_encoding(ENCODING_PRESETS[enc_label])

    st.header("3) 공통 프롬프트 (입력 토큰에 포함)")
    prompt = st.text_area(
        "모든 행의 입력 앞(또는 뒤)에 붙일 프롬프트",
        value="",
        placeholder="예) 다음 형식으로 답변하세요: ...",
        height=120,
    )
    prompt_pos = st.radio("프롬프트 위치", ["앞에 붙이기 (prefix)", "뒤에 붙이기 (suffix)"], horizontal=True, index=0)

    st.header("4) 옵션")
    col_sep = st.text_input("열 결합 구분자", value=" | ")
    include_colnames = st.checkbox("열 이름도 함께 결합(입력/출력 본문 앞에 `컬럼명: 값` 형태)", value=False)
    show_stats = st.checkbox("요약 통계 표시", value=True)

if uploaded is None:
    st.info("좌측 사이드바에서 엑셀 파일을 업로드하면 열 선택 UI가 나타납니다.")
    st.stop()

# 여러 시트 지원
xlsx = pd.ExcelFile(uploaded)
sheet = st.selectbox("시트 선택", xlsx.sheet_names, index=0)
df = pd.read_excel(xlsx, sheet_name=sheet)

if df.empty:
    st.warning("선택한 시트가 비어 있습니다.")
    st.stop()

st.subheader("열 선택")
cols = list(df.columns)
left, right = st.columns(2)
with left:
    input_cols = st.multiselect("Input에 포함할 열", cols)
with right:
    output_cols = st.multiselect("Output에 포함할 열 (정답/요약 등)", cols)

def build_text(row, columns, sep, include_names=False):
    if not columns:
        return ""
    if include_names:
        parts = [f"{c}: {safe_str(row[c])}" for c in columns]
    else:
        parts = [safe_str(row[c]) for c in columns]
    return sep.join(parts)

# 계산 버튼
run = st.button("토큰 계산 실행", type="primary", use_container_width=True)

if not run:
    st.stop()

# 본 계산
input_texts = []
output_texts = []
input_tokens = []
output_tokens = []
total_tokens = []

for _, row in df.iterrows():
    base_input = build_text(row, input_cols, col_sep, include_colnames)
    base_output = build_text(row, output_cols, col_sep, include_colnames)

    # 프롬프트 적용 (입력 텍스트에만 반영)
    if prompt:
        if prompt_pos.startswith("앞"):
            final_input = (prompt + ("\n" if base_input else "")) + base_input
        else:
            final_input = base_input + (("\n" + prompt) if base_input else prompt)
    else:
        final_input = base_input

    itoks = count_tokens(final_input, enc)
    otoks = count_tokens(base_output, enc)

    input_texts.append(final_input)
    output_texts.append(base_output)
    input_tokens.append(itoks)
    output_tokens.append(otoks)
    total_tokens.append(itoks + otoks)

result = df.copy()
result["__INPUT_TEXT__"] = input_texts
result["__OUTPUT_TEXT__"] = output_texts
result["input_tokens"] = input_tokens
result["output_tokens"] = output_tokens
result["total_tokens"] = total_tokens

# 미리보기
st.subheader("결과 미리보기")
st.dataframe(
    result[["input_tokens", "output_tokens", "total_tokens", "__INPUT_TEXT__", "__OUTPUT_TEXT__"] + cols].head(50),
    use_container_width=True,
)

# 요약 통계
if show_stats:
    st.markdown("### 요약 통계")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("행 수", len(result))
        st.metric("입력 토큰 합계", int(sum(input_tokens)))
    with c2:
        st.metric("출력 토큰 합계", int(sum(output_tokens)))
        st.metric("총 토큰 합계", int(sum(total_tokens)))
    with c3:
        st.metric("행당 평균 입력 토큰", round(sum(input_tokens)/max(len(result),1), 2))
        st.metric("행당 평균 총 토큰", round(sum(total_tokens)/max(len(result),1), 2))

# 다운로드
st.subheader("다운로드")
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
base_name = f"token_count_{sheet}_{ENCODING_PRESETS[enc_label]}_{timestamp}"

csv_bytes = result.to_csv(index=False).encode("utf-8-sig")
st.download_button(
    label="CSV 다운로드",
    data=csv_bytes,
    file_name=f"{base_name}.csv",
    mime="text/csv",
    use_container_width=True,
)

# 엑셀 다운로드
out_io = io.BytesIO()
with pd.ExcelWriter(out_io, engine="openpyxl") as writer:
    result.to_excel(writer, index=False, sheet_name="tokens")
st.download_button(
    label="엑셀(.xlsx) 다운로드",
    data=out_io.getvalue(),
    file_name=f"{base_name}.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    use_container_width=True,
)

st.caption("주의: 토큰 수는 모델/토크나이저에 따라 상이할 수 있습니다. 이 도구는 선택한 tiktoken 인코딩 기준으로 계산합니다.")
