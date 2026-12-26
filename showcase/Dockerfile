# Chromium for demos. It has no route to the internet except through the egress proxy.
FROM mcr.microsoft.com/playwright/python:v1.63.0-noble
RUN pip install --no-cache-dir playwright==1.63.0 && mkdir -p /etc/chromium/policies/managed \
    /etc/opt/chrome/policies/managed /etc/opt/chrome_for_testing/policies/managed
COPY showcase/policy.json /etc/chromium/policies/managed/ccp.json
COPY showcase/policy.json /etc/opt/chrome/policies/managed/ccp.json
COPY showcase/policy.json /etc/opt/chrome_for_testing/policies/managed/ccp.json
COPY showcase/start.py /app/start.py
USER pwuser
CMD ["python3", "/app/start.py"]
