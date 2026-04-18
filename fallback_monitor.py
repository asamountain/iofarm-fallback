"""
iofarm-fallback: MQTT Data Timeout Monitor
==========================================
Detects data silence per node and fires Slack/webhook alerts.
Designed for ioCrops smart-farm infrastructure.

Author : Youn SeungJin (윤승진)
Context: Fallback alarm protocol — Group_91/92/93 design implementation
"""

import os
import time
import json
import logging
import threading
import requests
import paho.mqtt.client as mqtt
from datetime import datetime
from pathlib import Path
from typing import Dict

# ── Logging ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/fallback_monitor.log"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)

# ── Config (override via env vars) ─────────────────────────────────────────
MQTT_BROKER   = os.getenv("MQTT_BROKER",   "localhost")
MQTT_PORT     = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC    = os.getenv("MQTT_TOPIC",    "farms/+/nodes/+/data")  # wildcard per node
SLACK_WEBHOOK = os.getenv("SLACK_WEBHOOK", "")                       # required
ALERT_AFTER_SEC = int(os.getenv("ALERT_AFTER_SEC", "600"))           # 10 min default
LOG_PUSH_SCRIPT = Path(__file__).parent.parent / "scripts" / "log_pusher.sh"

# ── State ───────────────────────────────────────────────────────────────────
node_last_seen: Dict[str, float] = {}   # node_id → epoch timestamp
node_alerted:   Dict[str, bool]  = {}   # node_id → already alerted?


# ── MQTT callbacks ──────────────────────────────────────────────────────────
def on_connect(client, userdata, flags, rc):
    if rc == 0:
        log.info(f"Connected to MQTT broker {MQTT_BROKER}:{MQTT_PORT}")
        client.subscribe(MQTT_TOPIC)
        log.info(f"Subscribed to: {MQTT_TOPIC}")
    else:
        log.error(f"MQTT connection failed — rc={rc}")


def on_message(client, userdata, msg):
    """
    Topic format: farms/{farm_id}/nodes/{node_id}/data
    Reset silence counter for this node on every received message.
    """
    parts = msg.topic.split("/")
    try:
        farm_id = parts[1]
        node_id = parts[3]
        key     = f"{farm_id}/{node_id}"
    except IndexError:
        log.warning(f"Unexpected topic format: {msg.topic}")
        return

    now = time.time()
    was_silent = node_alerted.get(key, False)

    node_last_seen[key] = now
    node_alerted[key]   = False

    if was_silent:
        # Data resumed after an outage — send recovery alert
        log.info(f"[RECOVERED] {key} — data resumed")
        send_recovery_alert(farm_id, node_id)


# ── Alert functions ─────────────────────────────────────────────────────────
def send_slack(payload: dict):
    if not SLACK_WEBHOOK:
        log.warning("SLACK_WEBHOOK not set — alert skipped")
        return
    try:
        r = requests.post(SLACK_WEBHOOK, json=payload, timeout=5)
        r.raise_for_status()
        log.info("Slack alert sent")
    except requests.RequestException as e:
        log.error(f"Slack send failed: {e}")


def send_outage_alert(farm_id: str, node_id: str, silent_min: int):
    """
    Alert format matches Group_91 spec:
    'A농장 a노드에서의 데이터가 17:43:22분 경부터 n분간 데이터가 들어오지 않습니다!'
    """
    ts = datetime.now().strftime("%H:%M:%S")
    log_url = (
        f"https://github.com/iocrops/farms/{farm_id}-{node_id}/tree/main/logs"
    )
    text = (
        f":rotating_light: *[Data Outage]* {farm_id}농장 `{node_id}` 노드\n"
        f">{ts} 경부터 *{silent_min}분째* 데이터 수신 없음\n"
        f">로그: {log_url}\n"
        f">원인 파악 부탁드립니다."
    )
    send_slack({"text": text})
    # Trigger log collection in background
    trigger_log_push(farm_id, node_id)


def send_recovery_alert(farm_id: str, node_id: str):
    ts = datetime.now().strftime("%H:%M:%S")
    text = (
        f":white_check_mark: *[Recovered]* {farm_id}농장 `{node_id}` 노드\n"
        f">{ts} 데이터 수신 재개됨"
    )
    send_slack({"text": text})


# ── Log push ────────────────────────────────────────────────────────────────
def trigger_log_push(farm_id: str, node_id: str):
    """
    Calls log_pusher.sh non-blocking.
    Script runs on the node box via SSH and pushes /var/log/* to Git.
    """
    if not LOG_PUSH_SCRIPT.exists():
        log.warning(f"log_pusher.sh not found at {LOG_PUSH_SCRIPT}")
        return
    import subprocess
    subprocess.Popen(
        ["bash", str(LOG_PUSH_SCRIPT), farm_id, node_id],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    log.info(f"log_pusher.sh triggered for {farm_id}/{node_id}")


# ── Watchdog thread ─────────────────────────────────────────────────────────
def watchdog():
    """
    Polls node_last_seen every 60s.
    Fires alert once per outage (guarded by node_alerted flag).
    """
    log.info(f"Watchdog started — alert threshold: {ALERT_AFTER_SEC}s")
    while True:
        now = time.time()
        for key, last in list(node_last_seen.items()):
            silent_sec = now - last
            if silent_sec >= ALERT_AFTER_SEC and not node_alerted.get(key, False):
                farm_id, node_id = key.split("/")
                silent_min = int(silent_sec // 60)
                log.warning(f"[OUTAGE] {key} — silent for {silent_min}min")
                node_alerted[key] = True
                send_outage_alert(farm_id, node_id, silent_min)
        time.sleep(60)


# ── Entry point ─────────────────────────────────────────────────────────────
def main():
    Path("logs").mkdir(exist_ok=True)

    client = mqtt.Client(client_id="fallback-monitor")
    client.on_connect = on_connect
    client.on_message = on_message

    client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)

    # Watchdog runs in background thread
    t = threading.Thread(target=watchdog, daemon=True)
    t.start()

    log.info("iofarm-fallback monitor running — CTRL+C to stop")
    client.loop_forever()


if __name__ == "__main__":
    main()
