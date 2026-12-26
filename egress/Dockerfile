FROM python:3.12-slim-bookworm
COPY common /src/common
RUN pip install --no-cache-dir /src/common "redis>=8,<9"
COPY egress/ccp_egress /app/ccp_egress
WORKDIR /app
USER 65534:65534
CMD ["python", "-m", "ccp_egress.proxy"]
