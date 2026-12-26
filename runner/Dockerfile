FROM python:3.12-slim-bookworm
COPY common /src/common
COPY runner/requirements.txt /src/requirements.txt
RUN pip install --no-cache-dir /src/common -r /src/requirements.txt
COPY runner/ccp_runner /app/ccp_runner
WORKDIR /app
CMD ["python", "-m", "ccp_runner.main"]
