# iofarm-fallback

> **Smart-farm MQTT data-outage detector with automated log collection and Git-based remote diagnostics.**  
> 스마트팜 노드 데이터 끊김 감지 → Slack 알림 → 원격 로그 수집 → Git 푸시 자동화

---

## Problem (배경)

| Before | After |
|--------|-------|
| 관수리포트팀이 월/수/금 수동 차트 확인 | MQTT 5~20분 침묵 시 자동 감지 |
| 끊김 인지까지 **48~63시간** 소요 | **10분 이내** Slack 알림 발송 |
| 원인 파악 위해 **현장 출장 필수** | Git으로 `/var/log/*` 원격 수집 → 출장 없이 디버깅 |
| 고객 불만 누적 → CS 비용 증가 | 사후 리포트 문서화로 재발 방지 |

Background: at ioCrops (smart-farm IoT company), data outages on edge nodes were only noticed 48–63 hours after the fact, because detection relied on manual chart reviews (Mon/Wed/Fri). This tool cuts that window to under 10 minutes and eliminates the need for a field trip just to collect logs.

---

## Architecture

```
MQTT Broker
    │
    │  farms/{farm_id}/nodes/{node_id}/data
    ▼
fallback_monitor.py
    │
    ├─ [every message] → reset silence counter for that node
    │
    └─ [watchdog thread, every 60s]
           │
           ├─ silence ≥ threshold?
           │       ├─ YES → Slack alert + trigger log_pusher.sh
           │       └─ NO  → continue
           │
           └─ data resumed after outage?
                   └─ YES → Slack recovery alert
```

**log_pusher.sh flow:**
```
SSH into node box
    → tar /var/log/* + ~/.ioCrops/publisher/
    → git add / commit / push → farm-specific branch
Tech team reviews logs on GitHub (no field trip needed)
```

---

## Quick Start

```bash
# 1. Clone & install
git clone https://github.com/iocrops/iofarm-fallback.git
cd iofarm-fallback
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# Edit .env: set MQTT_BROKER, SLACK_WEBHOOK, ALERT_AFTER_SEC

# 3. Run
python src/fallback_monitor.py

# 4. (Optional) Install as systemd service for auto-start
sudo cp systemd/iofarm-fallback.service /etc/systemd/system/
sudo systemctl enable --now iofarm-fallback
journalctl -u iofarm-fallback -f
```

---

## Alert Examples (알림 예시)

**Outage detected:**
```
🚨 [Data Outage] 0101농장 `node_A` 노드
> 17:43:22 경부터 10분째 데이터 수신 없음
> 로그: https://github.com/iocrops/farms/0101-nodeA/tree/main/logs
> 원인 파악 부탁드립니다.
```

**Recovery:**
```
✅ [Recovered] 0101농장 `node_A` 노드
> 17:54:01 데이터 수신 재개됨
```

---

## Configuration

| Variable | Default | Description |
|---|---|---|
| `MQTT_BROKER` | `localhost` | MQTT broker IP |
| `MQTT_PORT` | `1883` | MQTT port |
| `MQTT_TOPIC` | `farms/+/nodes/+/data` | Topic pattern (+ = wildcard) |
| `SLACK_WEBHOOK` | _(required)_ | Slack incoming webhook URL |
| `ALERT_AFTER_SEC` | `600` | Silence duration before alert (seconds) |
| `SSH_KEY` | `~/.ssh/iocrops_farm_rsa` | SSH key for node box access |

---

## File Structure

```
iofarm-fallback/
├── src/
│   └── fallback_monitor.py   # Main monitor (MQTT + watchdog + alerts)
├── scripts/
│   └── log_pusher.sh         # SSH → collect /var/log/* → git push
├── systemd/
│   └── iofarm-fallback.service  # Auto-start on server reboot
├── docs/
│   └── architecture.md       # Full system design (links to Figma diagrams)
├── .env.example
├── requirements.txt
└── README.md
```

---

## Design Context

This tool implements the **Fallback Alarm Protocol** designed for ioCrops smart-farm infrastructure.  
Full system architecture diagrams (Group_91, 92, 93): see [`docs/architecture.md`](docs/architecture.md)

Key design decisions:
- **MQTT wildcard subscription** — single monitor instance covers all farms/nodes
- **Per-node state tracking** — each node has independent silence counter and alerted flag
- **One alert per outage** — `node_alerted` flag prevents spam during extended outages
- **Recovery notification** — tech team knows when it's safe to stop debugging
- **Non-blocking log push** — `subprocess.Popen` so monitor loop is never blocked

---

## Author

**Youn SeungJin (윤승진)**  
IoT Hardware QA Engineer  
[tech-san.vercel.app](https://tech-san.vercel.app)
