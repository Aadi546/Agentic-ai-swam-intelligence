FROM python:3.13-slim
RUN pip install --no-cache-dir pytest==9.1.1 ruff==0.17.5
RUN mkdir /workspace && chmod 755 /workspace
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /workspace
USER 65534:65534
