FROM python:3.12-alpine

LABEL org.opencontainers.image.title="KJ Cloud Hub" \
      org.opencontainers.image.description="云服务器销售系统（纯 Python 标准库 + SQLite）" \
      org.opencontainers.image.version="1.0.0"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    HOST=0.0.0.0 \
    PORT=8006 \
    DATA_DIR=/app/data \
    WEB_ROOT=/app/web

# 时区数据（金额/到期时间按东八区计算）
RUN apk add --no-cache tzdata \
 && cp /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
 && echo "Asia/Shanghai" > /etc/timezone \
 && adduser -u 10001 -D -H -s /sbin/nologin app

WORKDIR /app

COPY --chown=10001:10001 app ./app
COPY --chown=10001:10001 web ./web
COPY --chown=10001:10001 run.py ./run.py

RUN mkdir -p /app/data/backups && chown -R 10001:10001 /app/data

USER 10001:10001

EXPOSE 8006

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8006/api/health', timeout=3).status==200 else 1)"

CMD ["python3", "run.py"]