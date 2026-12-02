FROM python:3.13-slim
RUN pip install --no-cache-dir pytest==9.1.1 ruff==0.17.5 setuptools wheel
RUN mkdir -p /workspace /input /opt/sre && chmod 755 /workspace /input
COPY containers/run_check.py /opt/sre/run_check.py
COPY containers/prepare_environment.py /opt/sre/prepare_environment.py
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /workspace
USER 65534:65534
