FROM python:3.13-slim
COPY containers/registry_proxy.py /proxy.py
USER 65534:65534
ENTRYPOINT ["python", "/proxy.py"]
