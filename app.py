import streamlit as st
import json
import requests
import time
import re
import pandas as pd
import numpy as np
import pydeck as pdk
from pathlib import Path
from openai import OpenAI
from fpdf import FPDF

# --- 1. CONFIG ---
st.set_page_config(page_title="AI Voyage: Multi-Day Planner", layout="wide")
DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)

if 'itinerary' not in st.session_state: st.session_state['itinerary'] = None
if 'pois' not in st.session_state: st.session_state['pois'] = {}
if 'map_center' not in st.session_state: st.session_state['map_center'] = {"lat": 51.5074, "lon": -0.1278}
if 'weather' not in st.session_state: st.session_state['weather'] = None

# --- 2. ADVANCED FEATURES ---
def get_weather(lat, lon):
    url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&daily=temperature_2m_max&timezone=auto"
    try:
        res = requests.get(url, timeout=5).json()
        return res.get('daily', {"temperature_2m_max": [20, 21, 19, 22, 23, 20, 21]})
    except: return {"temperature_2m_max": [20, 21, 19, 22, 23, 20, 21]}

class PDF(FPDF):
    def header(self):
        self.set_font('Arial', 'B', 15)
        self.cell(0, 10, 'Your AI Voyage Itinerary', 0, 1, 'C')

def export_pdf(itin, pois, city):
    pdf = PDF()
    pdf.add_page()
    pdf.set_font("Arial", size=12)
    pdf.cell(200, 10, txt=f"Destination: {city}", ln=True)
    for day in itin.get('days', []):
        pdf.ln(5)
        pdf.set_font("Arial", 'B', 14)
        pdf.cell(200, 10, txt=f"Day {day.get('day')}", ln=True)
        pdf.set_font("Arial", size=11)
        for p in ['morning', 'afternoon', 'evening']:
            for act in day.get(p, []):
                name = pois.get(act['poi_id'], {}).get('name', 'Place')
                pdf.multi_cell(0, 10, txt=f"{p.upper()}: {name} - {act.get('why')}")
    return pdf.output(dest='S').encode('latin-1')

# --- 3. TOOLS (OSM & FALLBACK DATA) ---
def get_poi_data(city, email):
    # Fallback London Data if API fails
    fallback = {
        "pois": {
            "osm_1": {"poi_id": "osm_1", "name": "The British Museum", "lat": 51.5194, "lon": -0.1270},
            "osm_2": {"poi_id": "osm_2", "name": "Tower Bridge", "lat": 51.5055, "lon": -0.0754},
            "osm_3": {"poi_id": "osm_3", "name": "Covent Garden", "lat": 51.5117, "lon": -0.1240},
            "osm_4": {"poi_id": "osm_4", "name": "Hyde Park", "lat": 51.5073, "lon": -0.1657},
            "osm_5": {"poi_id": "osm_5", "name": "London Eye", "lat": 51.5033, "lon": -0.1195},
            "osm_6": {"poi_id": "osm_6", "name": "Westminster Abbey", "lat": 51.4994, "lon": -0.1273}
        },
        "center": {"lat": 51.5074, "lon": -0.1278},
        "weather": get_weather(51.5074, -0.1278)
    }

    ua = f"Infosys_Capstone_V4_{int(time.time())}"
    try:
        time.sleep(1.1)
        g_res = requests.get("https://nominatim.openstreetmap.org/search", 
                         params={"q": city, "format": "json", "limit": 1}, headers={"User-Agent": ua}, timeout=5)
        if g_res.status_code != 200 or not g_res.json(): return fallback
        g = g_res.json()
        lat, lon = float(g[0]["lat"]), float(g[0]["lon"])
        
        q = f'[out:json];node["tourism"](around:5000,{lat},{lon});out body;'
        o_res = requests.post("https://overpass-api.de/api/interpreter", data={'data': q}, timeout=10)
        o = o_res.json()
        
        pois = {f"osm_{e['id']}": {"poi_id": f"osm_{e['id']}", "name": e['tags'].get('name'), "lat": e.get('lat'), "lon": e.get('lon')} 
                for e in o.get('elements', []) if 'name' in e.get('tags', {})}
        
        return {"pois": pois if pois else fallback["pois"], "center": {"lat": lat, "lon": lon}, "weather": get_weather(lat, lon)}
    except:
        return fallback

# --- 4. AGENT BRAIN ---
def run_agent(prompt, api_key, email, target_city, num_days):
    # Mock Mode: Now generates as many days as the user selected
    if st.session_state.get("mock_mode"):
        st.info(f" Mock Mode: Generating {num_days}-Day Trip")
        data = get_poi_data(target_city, email)
        st.session_state['pois'].update(data['pois'])
        st.session_state['map_center'] = data['center']
        st.session_state['weather'] = data['weather']
        
        pids = list(data['pois'].keys())
        mock_json = {"days": []}
        
        # Distribute POIs across the selected number of days
        for i in range(num_days):
            # Pick 3 different POIs for each day from the list
            idx = (i * 3) % len(pids)
            day_data = {
                "day": i + 1,
                "morning": [{"poi_id": pids[idx], "why": "Start the day exploring here."}],
                "afternoon": [{"poi_id": pids[(idx + 1) % len(pids)], "why": "Discover local treasures."}],
                "evening": [{"poi_id": pids[(idx + 2) % len(pids)], "why": "Enjoy the evening atmosphere."}]
            }
            mock_json["days"].append(day_data)
            
        return json.dumps(mock_json)

    # Real AI Mode
    client = OpenAI(api_key=api_key)
    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "system", "content": "Return JSON itinerary with 'days' list."}, {"role": "user", "content": prompt}],
            response_format={"type": "json_object"}
        )
        return resp.choices[0].message.content
    except:
        st.warning("API Issue. Switching to Mock Mode...")
        st.session_state["mock_mode"] = True
        return run_agent(prompt, api_key, email, target_city, num_days)

# --- 5. UI LAYOUT ---
with st.sidebar:
    st.header(" Settings")
    api_key = st.text_input("OpenAI Key", type="password")
    u_email = st.text_input("Email", "student@example.com")
    st.checkbox(" Mock Mode (Bypass API)", value=True, key="mock_mode")
    if st.button("Reset Session"):
        st.session_state.clear()
        st.rerun()

st.title(" AI Voyage: Ultimate Travel Planner")

c1, c2 = st.columns([2, 1])
with c1:
    city_in = st.text_input("Where are we going?", "London")
with c2:
    days_in = st.slider("Trip Length (Days)", 1, 7, 3)

if st.button("Generate Portfolio-Ready Itinerary", type="primary"):
    with st.spinner("Agent is planning your trip..."):
        raw = run_agent(f"Plan a {days_in} day trip to {city_in}", api_key, u_email, city_in, days_in)
        if raw:
            st.session_state['itinerary'] = json.loads(raw)

# --- DISPLAY RESULTS ---
if st.session_state['itinerary']:
    itin = st.session_state['itinerary']
    
    # 1. Weather
    if st.session_state['weather']:
        st.subheader(" Forecast")
        w_cols = st.columns(7)
        temps = st.session_state['weather'].get('temperature_2m_max', [])
        for i, t in enumerate(temps[:7]):
            w_cols[i].metric(f"Day {i+1}", f"{t}°C")

    # 2. Day-by-Day View
    st.subheader(" Your Itinerary")
    # Add a selector to jump to a specific day or see all
    day_view = st.radio("View Schedule:", ["Show All Days"] + [f"Day {d['day']}" for d in itin['days']], horizontal=True)

    for d in itin.get('days', []):
        # Only show the day if "Show All" is selected or if it matches the radio button
        if day_view == "Show All Days" or day_view == f"Day {d['day']}":
            with st.expander(f"Day {d.get('day')} Schedule", expanded=True):
                cols = st.columns(3)
                for i, period in enumerate(['morning', 'afternoon', 'evening']):
                    with cols[i]:
                        st.write(f"**{period.title()}**")
                        for act in d.get(period, []):
                            p_info = st.session_state['pois'].get(act['poi_id'], {})
                            st.info(f"📍 {p_info.get('name', 'Place')}\n\n{act.get('why')}")

    # 3. PDF & Map
    st.divider()
    m_col1, m_col2 = st.columns([1, 3])
    with m_col1:
        st.write("### Actions")
        pdf_data = export_pdf(itin, st.session_state['pois'], city_in)
        st.download_button(" Download PDF", pdf_data, f"itinerary.pdf", "application/pdf")
    
    with m_col2:
        st.write("### Route Visualization")
        map_points = [{"lat": p['lat'], "lon": p['lon'], "name": p['name']} 
                      for p in st.session_state['pois'].values() if p.get('lat')]
        st.pydeck_chart(pdk.Deck(
            map_style="https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
            initial_view_state=pdk.ViewState(latitude=st.session_state['map_center']['lat'], longitude=st.session_state['map_center']['lon'], zoom=12),
            layers=[pdk.Layer("ScatterplotLayer", data=map_points, get_position="[lon, lat]", get_radius=200, get_color="[200, 30, 0]", pickable=True)],
            tooltip={"text": "{name}"}
        ))