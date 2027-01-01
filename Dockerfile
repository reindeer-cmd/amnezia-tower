FROM debian:bookworm-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3 \
        openssh-client \
        sshpass \
        qrencode \
        ca-certificates && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY app.py management.py clients.json ./
COPY backend ./backend
COPY static ./static

RUN mkdir -p /data

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"

CMD ["python3", "app.py"]
