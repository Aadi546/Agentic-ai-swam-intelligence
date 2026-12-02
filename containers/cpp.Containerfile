FROM gcc:14-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends cmake ninja-build python3 ca-certificates && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /workspace /input /opt/sre && chmod 755 /workspace /input
COPY containers/run_check.py /opt/sre/run_check.py
COPY containers/prepare_environment.py /opt/sre/prepare_environment.py
ENV HOME=/tmp CI=true
WORKDIR /workspace
USER 65534:65534
