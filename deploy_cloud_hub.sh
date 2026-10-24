#!/usr/bin/env bash
# =============================================================================
# KJ云主机 · Cloud_Hub 部署脚本
#
#   bash deploy_cloud_hub.sh            构建 + 启动 + 自检
#   bash deploy_cloud_hub.sh --proxy    额外写入 nginx cloud.inc（不动 default.conf）
#   bash deploy_cloud_hub.sh --status   只看状态
#   bash deploy_cloud_hub.sh --logs     跟日志
#
# 前置：已装 docker（含 compose v2）；同机已有 pay-hub 容器与 pay_hub_default 网络。
# =============================================================================
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

APP=cloud-hub
NET_APP=cloud_hub_default
NET_PAY=pay_hub_default
PROXY=token-hub-proxy
PROXY_DIR=/root/Token_Hub/proxy
HOST_PORT=8006
PROXY_PORT=8448

c_ok()   { printf '\033[32m✔\033[0m %s\n' "$*"; }
c_warn() { printf '\033[33m!\033[0m %s\n' "$*"; }
c_err()  { printf '\033[31m✘\033[0m %s\n' "$*"; }
c_step() { printf '\n\033[36m▶ %s\033[0m\n' "$*"; }

dc() {
  if docker compose version >/dev/null 2>&1; then docker compose "$@"
  else docker-compose "$@"; fi
}

# ---------------------------------------------------------------- status

status() {
  c_step "容器状态"
  docker ps --filter "name=^/${APP}$" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' || true
  echo
  c_step "健康检查"
  if docker exec "$APP" python3 -c "import urllib.request,sys;print(urllib.request.urlopen('http://127.0.0.1:${HOST_PORT}/api/health',timeout=4).read().decode())" 2>/dev/null; then
    c_ok "应用健康"
  else
    c_err "应用不健康，看日志：bash $0 --logs"
  fi
  echo
  c_step "网络"
  for n in "$NET_APP" "$NET_PAY"; do
    if docker network inspect "$n" >/dev/null 2>&1; then
      printf '  %-22s %s\n' "$n" "$(docker network inspect "$n" --format '{{range .Containers}}{{.Name}} {{end}}')"
    else
      c_warn "网络 $n 不存在"
    fi
  done
  echo
  c_step "磁盘与内存"
  df -h / | tail -1
  free -m | head -2
}

# ---------------------------------------------------------------- deploy

deploy() {
  c_step "1/6 环境检查"
  command -v docker >/dev/null || { c_err "没有 docker"; exit 1; }
  c_ok "docker $(docker version --format '{{.Server.Version}}')"
  if ! docker network inspect "$NET_PAY" >/dev/null 2>&1; then
    c_warn "网络 $NET_PAY 不存在 —— 将无法用内网地址访问 pay-hub，支付请改用公网 https://<IP>:8004"
  else
    c_ok "网络 $NET_PAY 存在"
  fi
  if docker ps --format '{{.Names}}' | grep -qx pay-hub; then
    c_ok "pay-hub 在运行"
  else
    c_warn "没看到 pay-hub 容器，支付功能需稍后配置"
  fi

  c_step "2/6 准备数据目录"
  mkdir -p data data/backups
  chmod 700 data
  c_ok "$(pwd)/data"

  c_step "3/6 构建镜像"
  if ! dc build; then c_err "构建失败"; exit 1; fi
  c_ok "镜像构建完成"

  c_step "4/6 启动容器"
  if ! dc up -d; then c_err "启动失败"; exit 1; fi
  c_ok "已启动，等待健康检查…"

  for i in $(seq 1 30); do
    if docker exec "$APP" python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:${HOST_PORT}/api/health',timeout=2)" 2>/dev/null; then
      c_ok "健康检查通过（${i}s）"
      break
    fi
    sleep 1
    [ "$i" = 30 ] && c_warn "30 秒内未通过健康检查，继续但请查日志"
  done

  c_step "5/6 初始化凭据"
  if [ -f data/INITIAL_ADMIN_PASSWORD.txt ]; then
    echo "  管理员账号：admin@kj.local"
    echo "  初始密码　：$(cat data/INITIAL_ADMIN_PASSWORD.txt)"
    c_warn "登录后请立刻在 /admin/settings 修改密码"
  else
    c_warn "没有找到 data/INITIAL_ADMIN_PASSWORD.txt（可能数据库已存在）"
  fi

  c_step "6/6 反代提示"
  if docker inspect "$PROXY" >/dev/null 2>&1; then
    if docker network inspect "$NET_APP" --format '{{range .Containers}}{{.Name}}{{end}}' 2>/dev/null | grep -q "$PROXY"; then
      c_ok "$PROXY 已接入 $NET_APP"
    else
      c_warn "$PROXY 未接入 $NET_APP，执行：docker network connect $NET_APP $PROXY"
    fi
    if docker port "$PROXY" 2>/dev/null | grep -q ":${HOST_PORT}"; then
      c_ok "代理已映射 ${HOST_PORT}"
    else
      c_warn "代理未映射 ${HOST_PORT} → 在 /root/Token_Hub/docker-compose.yml 的 proxy.ports 加 \"${HOST_PORT}:${PROXY_PORT}\" 后 dc up -d proxy"
    fi
  else
    c_warn "没找到代理容器 $PROXY"
  fi

  if [ "${1:-}" = "--proxy" ]; then
    write_proxy_inc
  fi

  echo
  c_ok "部署完成"
  echo "  本机测试：curl -s http://127.0.0.1:${HOST_PORT}/api/health"
  echo "  内网访问：http://${APP}:${HOST_PORT}/"
  echo "  公网访问：https://<服务器IP>:${HOST_PORT}/   （需完成反代映射）"
  echo "  查看状态：bash $0 --status"
}

# ---------------------------------------------------------------- proxy inc

write_proxy_inc() {
  c_step "写入 nginx 片段"
  [ -d "$PROXY_DIR" ] || { c_err "$PROXY_DIR 不存在"; return 1; }
  local f="$PROXY_DIR/cloud.inc"
  if [ -f "$f" ]; then
    cp -a "$f" "${f}.bak.$(date +%s)"
    c_warn "已备份旧文件"
  fi
  cat > "$f" <<EOF
location / {
    set \$cloud http://${APP}:${HOST_PORT};
    proxy_pass \$cloud;
    proxy_http_version 1.1;
    proxy_set_header Host              \$http_host;
    proxy_set_header X-Real-IP         \$remote_addr;
    proxy_set_header X-Forwarded-For   \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;
    proxy_connect_timeout 15s;
    proxy_send_timeout    120s;
    proxy_read_timeout    120s;
}
EOF
  c_ok "已写入 $f"
  echo
  c_warn "还需手动在 default.conf 加 server 块（listen ${PROXY_PORT} ssl; … include /etc/nginx/conf.d/cloud.inc;）"
  echo "  然后：docker exec $PROXY nginx -t && docker exec $PROXY nginx -s reload"

  if docker exec "$PROXY" nginx -t 2>&1 | tail -3; then :; fi
}

# ---------------------------------------------------------------- main

case "${1:-}" in
  --status) status ;;
  --logs)   dc logs -f --tail=100 ;;
  --proxy)  deploy --proxy ;;
  "")       deploy ;;
  *)        echo "用法: bash $0 [--proxy|--status|--logs]"; exit 1 ;;
esac