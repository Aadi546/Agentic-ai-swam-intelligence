import runpy
from pathlib import Path

import streamlit as st

st.set_page_config(page_title='Autonomous AI SRE Swarm', page_icon='🔎', layout='wide')
area = st.sidebar.radio('Workspace', ['Repository Analyser', 'CI Demo', 'Calculator CI'], key='workspace')
page = 'ci_demo.py' if area in ('CI Demo', 'Calculator CI') else 'workbench.py'
runpy.run_path(str(Path(__file__).with_name(page)), run_name='__main__')
