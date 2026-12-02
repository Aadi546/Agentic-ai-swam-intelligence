FROM node:22-slim
RUN mkdir /workspace && chmod 755 /workspace
ENV HOME=/tmp CI=true
WORKDIR /workspace
USER 65534:65534
