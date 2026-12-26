FROM node:22-bookworm-slim AS botpage
WORKDIR /botpage
COPY agent/botpage/package.json agent/botpage/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY agent/botpage/ ./
RUN npm run build && npm run scan

FROM mcr.microsoft.com/playwright/python:v1.63.0-noble
COPY common /src/common
COPY agent/pyproject.toml /src/agent/pyproject.toml
COPY agent/ccp_agent /src/agent/ccp_agent
RUN pip install --no-cache-dir /src/common /src/agent playwright==1.63.0
COPY --from=botpage /botpage/dist /app/botpage
COPY fixtures /app/fixtures
RUN mkdir -p /clip-cache && chown pwuser /clip-cache
ENV BOTPAGE_DIR=/app/botpage FIXTURES_DIR=/app/fixtures CLIP_CACHE=/clip-cache HOME=/tmp
WORKDIR /app
USER pwuser
CMD ["python3", "-m", "ccp_agent.main"]
