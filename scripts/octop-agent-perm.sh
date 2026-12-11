#!/bin/bash
# octop 容器新建的专家目录属主是 octop 用户，self_backend 需要能写 inbox/outbox。
# 安装： sudo cp scripts/octop-agent-perm.sh /usr/local/bin/ && sudo chmod +x /usr/local/bin/octop-agent-perm.sh
#        echo "*/1 * * * * root /usr/local/bin/octop-agent-perm.sh" | sudo tee /etc/cron.d/octop-agent-perm
for d in /opt/octop/data/agents/*; do
  [ -d "$d" ] || continue
  chmod 0777 "$d" 2>/dev/null
  for s in inbox outbox; do
    mkdir -p "$d/$s" 2>/dev/null
    chmod 0777 "$d/$s" 2>/dev/null
    chmod 0666 "$d/$s"/* 2>/dev/null
  done
done