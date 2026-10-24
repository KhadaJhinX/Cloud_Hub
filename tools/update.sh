#!/bin/bash
# 更新 Cloud_Hub 源码并重建容器
set -eu
cd /root/Cloud_Hub

echo "== 1. 语法自检（用容器内 python3.12；宿主 python3.6 会误报） =="
FILES="app/core.py app/payments.py app/webapp.py app/views_shop.py \
app/views_admin.py app/views_common.py app/store.py app/provision.py \
app/drivers/base.py app/drivers/builtin.py app/drivers/integrations.py \
app/drivers/clouds.py run.py"
set +e
docker run --rm -v /root/Cloud_Hub:/w -w /w python:3.12-alpine \
     python -m py_compile $FILES 2>&1 | tail -6
RC=${PIPESTATUS[0]}
set -e
if [ "$RC" -ne 0 ]; then echo "py_compile 失败（rc=$RC），中止"; exit 1; fi
echo "py_compile OK"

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
