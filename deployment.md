# Girlfriend AI Backend — VPS Deployment Guide

End-to-end guide to deploy this FastAPI backend on a Linux VPS without conflicting with other services that commonly use port **8000**.

The app listens on **`APP_PORT` (default: `8100`)** on the VPS. Public HTTPS traffic goes through **Nginx** on ports 80/443.

---

## Table of contents

1. [Architecture](#architecture)
2. [Requirements](#requirements)
3. [Port strategy](#port-strategy)
4. [VPS initial setup](#vps-initial-setup)
5. [Install system dependencies](#install-system-dependencies)
6. [MongoDB and Redis](#mongodb-and-redis)
7. [Deploy the application](#deploy-the-application)
8. [Environment variables](#environment-variables)
9. [systemd service](#systemd-service)
10. [Nginx reverse proxy (HTTP + WebSocket)](#nginx-reverse-proxy-http--websocket)
11. [SSL with Let's Encrypt](#ssl-with-lets-encrypt)
12. [Firewall](#firewall)
13. [Verify deployment](#verify-deployment)
14. [API reference for clients](#api-reference-for-clients)
15. [Updates and rollback](#updates-and-rollbacks)
16. [Troubleshooting](#troubleshooting)

---

## Architecture

```mermaid
flowchart LR
  Client[Mobile / Web client]
  Nginx[Nginx :443]
  App[Uvicorn FastAPI :8100]
  Mongo[(MongoDB)]
  Redis[(Redis)]
  APIs[External APIs\nGrok, Deepgram, Sarvam, etc.]

  Client -->|HTTPS / WSS| Nginx
  Nginx -->|HTTP / WS proxy| App
  App --> Mongo
  App --> Redis
  App --> APIs
```

| Component | Default port | Notes |
|-----------|--------------|--------|
| Nginx (public) | 80, 443 | Only these should be exposed to the internet |
| This backend | **8100** | Bound to `127.0.0.1` — not exposed directly |
| MongoDB | 27017 | Keep on localhost or private network |
| Redis | 6379 | Keep on localhost or private network |

---

## Requirements

### VPS (minimum)

| Resource | Recommendation |
|----------|----------------|
| OS | Ubuntu 22.04 LTS or 24.04 LTS (Debian 12 also works) |
| CPU | 2 vCPU |
| RAM | 4 GB (voice + LLM proxy workloads) |
| Disk | 20 GB SSD |
| Network | Outbound HTTPS to third-party APIs |

### External services (API keys in `.env`)

- **LLM**: `EVOLINK_API_KEY` or `XAI_API_KEY`
- **STT**: `DEEPGRAM_API_KEY`
- **TTS**: `SARVAM_API_KEY` and/or `ELEVENLABS_API_KEY`
- **MongoDB**: connection URI
- **Redis**: host (optional but recommended for session history)

---

## Port strategy

| Port | Typical use | This project |
|------|-------------|--------------|
| 8000 | Other FastAPI/Django dev servers | **Avoided** |
| 8100 | Dedicated port for this app | **`APP_PORT`** |
| 80/443 | Nginx, public web | Reverse proxy only |

To use a different port, set `APP_PORT` in `.env` and update the Nginx `proxy_pass` / systemd docs below to match.

Check for conflicts on the VPS:

```bash
sudo ss -tlnp | grep -E ':8100|:8000|:443'
```

---

## VPS initial setup

SSH into the server as a user with `sudo` access.

```bash
ssh deploy@YOUR_VPS_IP
```

Update packages and create an app user (recommended):

```bash
sudo apt update && sudo apt upgrade -y
sudo adduser --disabled-password --gecos "" girlfriend-ai
sudo usermod -aG sudo girlfriend-ai   # optional, if this user manages the app
```

---

## Install system dependencies

```bash
sudo apt install -y \
  python3 python3-venv python3-pip \
  git nginx certbot python3-certbot-nginx \
  build-essential
```

Install **MongoDB** and **Redis** locally, or use managed cloud instances (see next section).

---

## MongoDB and Redis

### Option A — Local on the VPS

**MongoDB** (Ubuntu):

```bash
# Follow official MongoDB 7.x install for your Ubuntu version:
# https://www.mongodb.com/docs/manual/tutorial/install-mongodb-on-ubuntu/

sudo systemctl enable mongod
sudo systemctl start mongod
```

**Redis**:

```bash
sudo apt install -y redis-server
sudo systemctl enable redis-server
sudo systemctl start redis-server
```

Use in `.env`:

```env
MONGODB_URI=mongodb://127.0.0.1:27017
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
```

### Option B — Managed (Atlas, Upstash, etc.)

Set `MONGODB_URI` and `REDIS_HOST` to your provider URLs. Ensure the VPS IP is allowlisted in the provider firewall.

---

## Deploy the application

### 1. Clone the repository

```bash
sudo mkdir -p /opt/girlfriend-ai
sudo chown $USER:$USER /opt/girlfriend-ai
cd /opt/girlfriend-ai

git clone YOUR_REPO_URL real_ai_human_backend
cd real_ai_human_backend
```

Replace `YOUR_REPO_URL` with your Git remote.

### 2. Python virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Production environment file

```bash
cp .env.example .env
nano .env
```

**Required changes for production:**

```env
APP_ENV=production
APP_PORT=8100
SECRET_KEY=<generate-a-long-random-string>

# LLM, STT, TTS keys — fill from your providers
EVOLINK_API_KEY=...
DEEPGRAM_API_KEY=...
SARVAM_API_KEY=...
# or ELEVENLABS_API_KEY=...

MONGODB_URI=mongodb://127.0.0.1:27017
REDIS_HOST=127.0.0.1
```

Generate a secret key:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Lock down permissions:

```bash
chmod 600 .env
```

### 4. Smoke test (manual)

```bash
source .venv/bin/activate
cd /opt/girlfriend-ai/real_ai_human_backend
uvicorn main:app --host 127.0.0.1 --port 8100 --workers 2
```

In another terminal on the VPS:

```bash
curl -s http://127.0.0.1:8100/health
# Expected: {"status":"ok","model":"grok-3"}
```

Stop the manual process (`Ctrl+C`) before enabling systemd.

---

## Environment variables

Copy from `.env.example`. Critical groups:

| Group | Variables |
|-------|-----------|
| App | `APP_NAME`, `APP_ENV`, `APP_PORT`, `SECRET_KEY` |
| LLM | `EVOLINK_API_KEY`, `GROK_MODEL`, or `XAI_API_KEY` |
| Voice STT | `DEEPGRAM_API_KEY`, `DEEPGRAM_MODEL` |
| Voice TTS | `REALTIME_TTS_PROVIDER`, `SARVAM_*` or `ELEVENLABS_*` |
| Data | `MONGODB_URI`, `REDIS_HOST`, `REDIS_PORT` |

The app loads `.env` from the project root via `pydantic-settings` (`config.py`).

---

## systemd service

Create a service unit so the API restarts on boot and crashes.

```bash
sudo nano /etc/systemd/system/girlfriend-ai.service
```

Paste (adjust `User` and paths if needed):

```ini
[Unit]
Description=Girlfriend AI FastAPI Backend
After=network.target mongod.service redis-server.service
Wants=mongod.service redis-server.service

[Service]
Type=simple
User=girlfriend-ai
Group=girlfriend-ai
WorkingDirectory=/opt/girlfriend-ai/real_ai_human_backend
Environment=PATH=/opt/girlfriend-ai/real_ai_human_backend/.venv/bin
ExecStart=/opt/girlfriend-ai/real_ai_human_backend/.venv/bin/uvicorn main:app \
  --host 127.0.0.1 \
  --port 8100 \
  --workers 2 \
  --proxy-headers \
  --forwarded-allow-ips='*'
Restart=always
RestartSec=5

# Hardening (optional)
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

**Note:** Port `8100` here must match `APP_PORT` in `.env` if you change it. Uvicorn binds the process; `APP_PORT` is used when running `python main.py` locally.

Enable and start:

```bash
sudo chown -R girlfriend-ai:girlfriend-ai /opt/girlfriend-ai
sudo systemctl daemon-reload
sudo systemctl enable girlfriend-ai
sudo systemctl start girlfriend-ai
sudo systemctl status girlfriend-ai
```

Logs:

```bash
journalctl -u girlfriend-ai -f
```

---

## Nginx reverse proxy (HTTP + WebSocket)

Voice chat uses WebSockets at `/ws/voice/{user_id}`. Nginx must upgrade connections.

Replace `api.yourdomain.com` with your domain.

```bash
sudo nano /etc/nginx/sites-available/girlfriend-ai
```

```nginx
upstream girlfriend_ai_backend {
    server 127.0.0.1:8100;
    keepalive 32;
}

server {
    listen 80;
    server_name api.yourdomain.com;

    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl http2;
    server_name api.yourdomain.com;

    # SSL paths filled by certbot (see next section)
    # ssl_certificate /etc/letsencrypt/live/api.yourdomain.com/fullchain.pem;
    # ssl_certificate_key /etc/letsencrypt/live/api.yourdomain.com/privkey.pem;

    client_max_body_size 20M;

    location / {
        proxy_pass http://girlfriend_ai_backend;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # WebSocket support
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400;
        proxy_send_timeout 86400;
    }
}
```

Enable the site:

```bash
sudo ln -s /etc/nginx/sites-available/girlfriend-ai /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

---

## SSL with Let's Encrypt

Point DNS **A record** for `api.yourdomain.com` to the VPS IP first.

```bash
sudo certbot --nginx -d api.yourdomain.com
```

Certbot updates the Nginx SSL directives and sets up auto-renewal.

Renewal test:

```bash
sudo certbot renew --dry-run
```

---

## Firewall

Allow SSH, HTTP, and HTTPS only. Do **not** expose 8100 publicly.

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
sudo ufw status
```

---

## Verify deployment

| Check | Command |
|-------|---------|
| systemd running | `systemctl is-active girlfriend-ai` |
| Local health | `curl -s http://127.0.0.1:8100/health` |
| Public health | `curl -s https://api.yourdomain.com/health` |
| WebSocket | Connect client to `wss://api.yourdomain.com/ws/voice/{user_id}` |

Example text chat:

```bash
curl -s -X POST https://api.yourdomain.com/api/chat/text \
  -H "Content-Type: application/json" \
  -d '{"user_id":"test-user","session_id":"sess-1","message":"Hello"}'
```

---

## API reference for clients

Base URL: `https://api.yourdomain.com`

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Liveness check |
| `POST` | `/api/chat/text` | Text chat (JSON body: `user_id`, `session_id`, `message`) |
| `GET` | `/api/history/{user_id}/sessions` | List sessions |
| `GET` | `/api/history/{user_id}/session/{session_id}` | Session messages |
| `DELETE` | `/api/history/{user_id}/session/{session_id}` | Clear session |
| `GET` | `/api/history/{user_id}/profile` | User profile |
| `PATCH` | `/api/history/{user_id}/profile` | Update profile |
| `WS` | `/ws/voice/{user_id}` | Real-time voice (use `wss://` in production) |

Frontend CORS is currently `allow_origins=["*"]` in `main.py`. For production you may want to restrict origins to your app domain.

---

## Updates and rollback

```bash
cd /opt/girlfriend-ai/real_ai_human_backend
git pull origin main
source .venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart girlfriend-ai
curl -s http://127.0.0.1:8100/health
```

Rollback:

```bash
git checkout <previous-commit-sha>
pip install -r requirements.txt
sudo systemctl restart girlfriend-ai
```

---

## Troubleshooting

### Service won't start

```bash
journalctl -u girlfriend-ai -n 100 --no-pager
```

Common causes: missing `.env`, invalid API keys, MongoDB/Redis not running.

### `Address already in use` on 8100

```bash
sudo ss -tlnp | grep 8100
```

Change `APP_PORT` and systemd/Nginx to another free port (e.g. `8101`).

### Redis warning at startup

Log: `Redis not available — history will not persist`. Fix Redis connection or ignore if you only need MongoDB persistence.

### WebSocket disconnects behind Nginx

Ensure `Upgrade` and `Connection` headers are set (see Nginx config). Increase `proxy_read_timeout` for long voice sessions.

### 502 Bad Gateway from Nginx

- Confirm backend: `curl http://127.0.0.1:8100/health`
- Check `systemctl status girlfriend-ai`
- Validate `upstream` port matches running process

### High memory usage

Reduce Uvicorn workers in systemd (`--workers 1` on small VPS) or upgrade RAM.

---

## Quick reference

| Item | Value |
|------|--------|
| App port (internal) | `8100` (`APP_PORT`) |
| Bind address | `127.0.0.1` (via systemd) |
| Public URL | `https://api.yourdomain.com` |
| Health | `GET /health` |
| Voice WS | `wss://api.yourdomain.com/ws/voice/{user_id}` |
| Service name | `girlfriend-ai` |
| Project path | `/opt/girlfriend-ai/real_ai_human_backend` |
