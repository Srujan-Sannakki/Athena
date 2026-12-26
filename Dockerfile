FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall -y setuptools \
    && python -m pip check \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.12/ensurepip \
    && groupadd -r athena && useradd -r -g athena athena
COPY core core
COPY studio studio
COPY web/studio web/studio
COPY runs.py athena.py ./
USER athena
EXPOSE 8010
CMD ["uvicorn","studio.local:app","--host","0.0.0.0","--port","8010","--no-access-log","--no-server-header","--limit-concurrency","80","--timeout-keep-alive","5","--proxy-headers","--forwarded-allow-ips=172.30.55.2"]
