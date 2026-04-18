#!/usr/bin/env bash
# =============================================================================
# log_pusher.sh
# Triggered by fallback_monitor.py when a node goes silent.
#
# Flow (matches Group_91 diagram):
#   1. SSH into node box
#   2. Collect /var/log/* + sensor_publisher logs
#   3. git add → commit → push to farm-specific branch
#   4. Tech team can review logs remotely without a field trip
#
# Usage: ./log_pusher.sh <farm_id> <node_id>
# =============================================================================

set -euo pipefail

FARM_ID="${1:?'Usage: log_pusher.sh <farm_id> <node_id>'}"
NODE_ID="${2:?'Usage: log_pusher.sh <farm_id> <node_id>'}"

# ── Config (override via env) ─────────────────────────────────────────────
NODE_SSH_USER="${NODE_SSH_USER:-pi}"
NODE_SSH_HOST="${NODE_SSH_HOST:-${FARM_ID}-${NODE_ID}.local}"   # mDNS hostname
SSH_KEY="${SSH_KEY:-$HOME/.ssh/iocrops_farm_rsa}"
REPO_DIR="${REPO_DIR:-/tmp/farm-logs-${FARM_ID}-${NODE_ID}}"
REMOTE_REPO="git@github.com:iocrops/farms.git"
BRANCH="${FARM_ID}-${NODE_ID}-logs"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")

echo "[log_pusher] farm=${FARM_ID} node=${NODE_ID} ts=${TIMESTAMP}"

# ── 1. SSH: collect logs from node box ───────────────────────────────────
TMP_LOGS="/tmp/node_logs_${FARM_ID}_${NODE_ID}_${TIMESTAMP}"

ssh -i "$SSH_KEY" -o ConnectTimeout=10 \
    "${NODE_SSH_USER}@${NODE_SSH_HOST}" \
    "tar czf - /var/log/ ~/.ioCrops/publisher/ 2>/dev/null || true" \
    > "${TMP_LOGS}.tar.gz"

echo "[log_pusher] logs collected from ${NODE_SSH_HOST}"

# ── 2. Clone or pull farm repo ────────────────────────────────────────────
if [ ! -d "$REPO_DIR/.git" ]; then
    git clone "$REMOTE_REPO" "$REPO_DIR"
fi

cd "$REPO_DIR"
git fetch origin
git checkout "$BRANCH" 2>/dev/null || git checkout -b "$BRANCH"
git pull origin "$BRANCH" 2>/dev/null || true

# ── 3. Extract logs into repo ─────────────────────────────────────────────
LOG_DEST="${REPO_DIR}/${FARM_ID}/${NODE_ID}/${TIMESTAMP}"
mkdir -p "$LOG_DEST"
tar xzf "${TMP_LOGS}.tar.gz" -C "$LOG_DEST"

# Symlink latest → most recent snapshot for easy access
ln -sfn "$TIMESTAMP" "${REPO_DIR}/${FARM_ID}/${NODE_ID}/latest"

# ── 4. Git commit & push ──────────────────────────────────────────────────
git add .
git commit -m "logs(${FARM_ID}/${NODE_ID}): outage snapshot ${TIMESTAMP}

Auto-collected by fallback_monitor on data silence.
Farm : ${FARM_ID}
Node : ${NODE_ID}
Time : ${TIMESTAMP}
" || echo "[log_pusher] nothing new to commit"

git push origin "$BRANCH"
echo "[log_pusher] pushed to branch ${BRANCH} ✓"

# ── 5. Cleanup ────────────────────────────────────────────────────────────
rm -f "${TMP_LOGS}.tar.gz"
echo "[log_pusher] done"
