# streamlit_mq_dashboard.py
import streamlit as st
import serial, json, time, threading, queue, os
import pandas as pd
import joblib
from datetime import datetime

# ---------- USER CONFIG ----------
SERIAL_PORT = st.sidebar.text_input("Serial port", "/dev/ttyUSB0")
BAUD = st.sidebar.number_input("Baud", value=115200)
READ_HZ = st.sidebar.number_input("Read Hz", value=1)
LOG_CSV = st.sidebar.text_input("Log CSV", "mq135_live_log.csv")
MODEL_PATH = st.sidebar.text_input("Model path (optional)", "model.joblib")
USE_MODEL = os.path.exists(MODEL_PATH)
# ---------------------------------

st.title("MQ-135 Live — Demo Dashboard")

q = queue.Queue(maxsize=1000)

# serial read thread
def serial_reader(port, baud, q, hz):
    try:
        ser = serial.Serial(port, baud, timeout=1)
        time.sleep(1.5)
    except Exception as e:
        q.put({"_error": str(e)})
        return
    while True:
        try:
            line = ser.readline().decode(errors="ignore").strip()
            if not line: 
                time.sleep(1.0/hz); continue
            # try JSON first
            try:
                obj = json.loads(line)
                obj['_ts'] = time.time()
                q.put(obj)
            except Exception:
                # fallback: first numeric in line
                import re
                m = re.search(r'([-+]?\d+(\.\d+)?)', line)
                if m:
                    q.put({"value": float(m.group(1)), "_raw": line, "_ts": time.time()})
        except Exception as ex:
            q.put({"_error": str(ex)})
            break

# start thread once
if 'thread_started' not in st.session_state:
    st.session_state.thread_started = True
    t = threading.Thread(target=serial_reader, args=(SERIAL_PORT, BAUD, q, READ_HZ), daemon=True)
    t.start()

# load model if present
model = None
if USE_MODEL:
    try:
        model = joblib.load(MODEL_PATH)
        st.sidebar.success("Model loaded")
    except Exception as e:
        st.sidebar.error(f"Model load error: {e}")
        USE_MODEL = False

# data frame store
if 'df' not in st.session_state:
    st.session_state.df = pd.DataFrame(columns=["ts","value","state","raw"])

# read from queue and update df
def drain_queue(q, df, max_rows=5000):
    while not q.empty():
        item = q.get()
        if '_error' in item:
            st.error("Serial error: " + item['_error'])
            continue
        ts = datetime.fromtimestamp(item.get('_ts', time.time()))
        # accept different keys: value, rs_kOhm, pct_over_baseline
        if 'value' in item:
            val = item['value']
        elif 'rs_kOhm' in item:
            val = float(item['rs_kOhm'])
        elif 'pct_over_baseline' in item:
            val = float(item['pct_over_baseline'])
        elif 'vout' in item:
            val = float(item['vout'])
        else:
            # fallback: try to parse any numeric
            val = None
        state = item.get('state','')
        raw = item.get('_raw', json.dumps(item))
        df.loc[len(df)] = [ts, val, state, raw]
        # trim
        if len(df) > max_rows:
            df = df.iloc[-max_rows:].reset_index(drop=True)
    return df

st.sidebar.markdown("**Controls**")
if st.sidebar.button("Clear log"):
    st.session_state.df = st.session_state.df.iloc[0:0]

# main UI layout
left, right = st.columns([3,1])
with left:
    st.subheader("Live values (last 200)")
    st.session_state.df = drain_queue(q, st.session_state.df)
    if st.session_state.df['value'].notnull().any():
        chart_df = st.session_state.df.dropna(subset=['value']).tail(200)
        st.line_chart(chart_df.set_index('ts')['value'])
    else:
        st.write("Waiting for numeric readings...")

    st.subheader("Recent log (top)")
    st.dataframe(st.session_state.df.tail(10).sort_index(ascending=False), height=240)

with right:
    st.subheader("Current status")
    last = None
    if len(st.session_state.df):
        last = st.session_state.df.iloc[-1]
    if last is not None and pd.notnull(last['value']):
        val = last['value']
        st.metric("Last value", f"{val:.3f}")
        st.metric("State", last['state'] if last['state'] else "—")
        # model inference
        if USE_MODEL and model is not None:
            try:
                # adapt this to how your model expects features
                X = [[val]]
                pred = model.predict(X)
                st.success(f"Model: {pred[0]}")
            except Exception as e:
                st.error("Model predict error: " + str(e))
    else:
        st.write("No value yet.")

# CSV logging button (append)
if st.sidebar.button("Save snapshot CSV"):
    st.session_state.df.to_csv(LOG_CSV, index=False)
    st.sidebar.success(f"Saved {LOG_CSV}")

# auto-save every N rows
if len(st.session_state.df) and len(st.session_state.df) % 50 == 0:
    try:
        st.session_state.df.to_csv(LOG_CSV, index=False)
    except Exception:
        pass

