#!/bin/bash
# 更新 Cloud_Hub 源码并重建容器
set -eu
cd /root/Cloud_Hub

echo "== 1. 语法自检 =="
python3 -m py_compile app/core.py app/payments.py app/webapp.py && echo "py_compile OK"

echo "== 2. 重建镜像 =="
if docker compose version >/dev/null 2>&1; then DC="docker compose"; else DC="docker-compose"; fi
$DC build 2>&1 | tail -4

echo "== 3. 重启容器 =="
$DC up -d 2>&1 | tail -4

echo "== 4. 等待健康 =="
for i in $(seq 1 40); do
  st=$(docker inspect -f '{{.State.Health.Status}}' cloud-hub 2>/dev/null || echo none)
  if [ "$st" = "healthy" ]; then echo "healthy（第 ${i} 次）"; break; fi
  sleep 2
done
docker ps --filter name=cloud-hub --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

echo "== 5. 设置签名风格（适配本机 Pay_Hub 的 legacy 拼接） =="
python3 - <<'PY'
import sqlite3
db = "/root/Cloud_Hub/data/cloud_hub.db"
c = sqlite3.connect(db)
for k, v in (("epay_sign_style", "legacy"),):
    if c.execute("select 1 from settings where key=?", (k,)).fetchone():
        c.execute("update settings set value=? where key=?", (v, k))
    else:
        c.execute("insert into settings(key,value) values(?,?)", (k, v))
c.commit()
print("  epay_sign_style =", c.execute("select value from settings where key='epay_sign_style'").fetchone()[0])
c.close()
PY

echo "== 6. 健康检查 =="
curl -s --max-time 10 http://127.0.0.1:18006/api/health; echo
curl -sk -o /dev/null -w '  8006 首页 %{http_code}\n' --max-time 10 https://127.0.0.1:8006/
echo "== done =="