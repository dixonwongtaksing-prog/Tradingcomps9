"""
Data fetch page: manual fetch + auto fetch status monitor.
"""

import streamlit as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from components.sidebar import render_sidebar
from config.company_registry import COMPANY_REGISTRY
from config.settings import DB_PATH, SECTOR_DISPLAY, SECTOR_ORDER
from fetcher.db_manager import DBManager
from fetcher.yf_fetcher import fetch_company_data
from fetcher.run_fetch import process_one_company
from fetcher.auto_fetch import get_fetch_status

render_sidebar()

st.title("Fetch Data")

# Auto fetch status
status = get_fetch_status()
if status["running"]:
    prog = status["progress"]
    total = status["total"]
    pct = int(prog / total * 100) if total else 0
    st.markdown(
        f'<div style="background:#EFF6FF;border:1px solid #BFDBFE;border-radius:8px;'
        f'padding:12px 16px;margin-bottom:16px;">'
        f'<span style="color:#1D4ED8;font-weight:600;">Auto fetch in progress</span>'
        f' <span style="color:#374151;">{prog}/{total} ({pct}%)</span>'
        f' <span style="color:#6B7280;font-size:12px;">· currently: {status["current_ticker"]}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    st.info("Data is being fetched automatically. Refresh the page to see updated progress.")

st.markdown(
    '<p style="color:#94A3B8;font-size:13px;margin:-8px 0 8px 0;">'
    'Data auto refreshes daily after 6 PM ET. Use the controls below for a manual fetch.</p>',
    unsafe_allow_html=True,
)

# Current DB status
db = DBManager(DB_PATH)
existing = db.get_all_latest_snapshots()

if existing:
    last_ts = db.get_last_fetch_time()
    st.markdown(
        f'<div style="background:#ECFDF5;border:1px solid #A7F3D0;border-radius:8px;'
        f'padding:12px 16px;margin-bottom:16px;">'
        f'<span style="color:#059669;font-weight:600;">{len(existing)} companies</span>'
        f' <span style="color:#374151;">in database</span>'
        f' <span style="color:#6B7280;font-size:12px;">· last fetched {str(last_ts)[:16] if last_ts else "unknown"}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        '<div style="background:#FEF3C7;border:1px solid #FCD34D;border-radius:8px;'
        'padding:12px 16px;margin-bottom:16px;">'
        '<span style="color:#92400E;font-weight:600;">Database is empty.</span>'
        ' <span style="color:#78350F;">Click fetch below or wait for auto refresh after 6 PM ET.</span>'
        '</div>',
        unsafe_allow_html=True,
    )

# Manual fetch controls
st.markdown(
    '<h4 style="font-size:14px;font-weight:600;border-left:3px solid #3B82F6;'
    'padding-left:10px;color:#374151;margin:20px 0 10px 0;">Manual Fetch</h4>',
    unsafe_allow_html=True,
)

col1, col2 = st.columns(2)

with col1:
    sector_options = ["All Sectors"] + [SECTOR_DISPLAY[s] for s in SECTOR_ORDER]
    sector_pick = st.selectbox("Sector", sector_options)

with col2:
    limit = st.number_input("Max companies (0 = all)", min_value=0, max_value=400, value=0, step=10)


if st.button("Fetch Data", type="primary", use_container_width=True):

    tickers = list(COMPANY_REGISTRY.items())

    if sector_pick != "All Sectors":
        sector_key = [k for k, v in SECTOR_DISPLAY.items() if v == sector_pick]
        if sector_key:
            tickers = [(t, i) for t, i in tickers if i["sector"] == sector_key[0]]

    if limit > 0:
        tickers = tickers[:limit]

    total = len(tickers)
    fetched = 0
    failed = 0
    fail_list = []

    progress_bar = st.progress(0, text=f"Fetching 0/{total}...")

    for idx, (ticker, info) in enumerate(tickers, 1):
        try:
            progress_bar.progress(idx / total, text=f"Fetching {idx}/{total}: {ticker}")

            raw = fetch_company_data(ticker)
            if raw is None:
                failed += 1
                fail_list.append(ticker)
                continue

            snapshot = process_one_company(ticker, info, raw)
            db.upsert_snapshot(snapshot)
            fetched += 1

            if idx < total:
                time.sleep(0.25)

        except Exception as e:
            failed += 1
            fail_list.append(f"{ticker} ({e})")

    progress_bar.progress(1.0, text="Done!")
    st.success(f"Fetched {fetched} of {total} companies. {failed} failed.")

    if fail_list:
        with st.expander(f"Failed tickers ({len(fail_list)})"):
            st.text("\n".join(fail_list))

    st.info("Navigate to any sector page to see the data.")
