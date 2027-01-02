# Potpal

A cozy, real-life Tamagotchi for houseplants — self-hosted on a home Linux Mint PC for **$0/month**.

Upload a photo of your plant and local AI identifies the species, picks the best watering interval and time of day, and generates 3 tailored care tips. Health stays at **100%** until the scheduled watering time; if overdue, the streak flame turns gray and HP drains over **48 hours** before the plant moves to the **Graveyard** permanently (no pause mode).

To water it, scan the printable **QR pot tag** and record a **10-second live watering video**. A local vision model verifies the video on an RTX 4070 Ti and **deletes the video immediately after verification**. Update your plant's photo anytime to refresh AI care tips from its latest state.

## Screenshots

| Plant Card | Printable QR Tag | Login Screen |
| :---: | :---: | :---: |
| <img src="docs/screenshots/app.png" width="245" alt="Potpal main plant card" /> | <img src="docs/screenshots/qr.png" width="245" alt="Potpal printable QR pot tag" /> | <img src="docs/screenshots/login.png" width="245" alt="Potpal login screen" /> |

## Architecture

```text
Mobile / Browser (HTTPS)
          |
          v
  [Tailscale Funnel]  --->  [Nginx Proxy]  (rate limits, security headers, internal /metrics)
                                  |
                                  v
                           [FastAPI Backend]  --->  [PostgreSQL 17]
                              |         |
                              v         v
                      [RustFS (S3)]  [Redis Queue]
                                          |
                                          v
                                   [Media Worker]
                                     - ffmpeg (extracts 3 frames, drops video)
                                     - Ollama + qwen2.5vl:7b (RTX 4070 Ti)

Observability (localhost only):
  Prometheus <--- backend:8000/metrics + node-exporter ---> Grafana (Plant Ops dashboard)

CI/CD:
  GitHub Actions (cloud check on ubuntu-latest -> self-hosted deploy on main push)
```

## Key Engineering Decisions

- **Delete videos immediately after AI verification:** Storing raw phone clips wastes disk and tunnel bandwidth. The worker extracts 3 lightweight frames with `ffmpeg`, runs verification, records only the verdict + short reason, and deletes the temporary upload.
- **100% local Vision AI (zero external API keys):** `qwen2.5vl:7b` on RTX 4070 Ti handles both watering video verification and plant species / watering schedule / care tips analysis directly from photos.
- **RustFS instead of MinIO:** Uses an actively maintained open-source S3-compatible store (Apache 2.0) running as non-root UID `10001`.
- **Async queue before GPU inference:** Redis decouples uploads from local AI checks, so concurrent users never block or crash the web server.
- **VRAM-friendly home hosting:** `OLLAMA_KEEP_ALIVE=2m` unloads the model when idle so the GPU stays free for normal desktop use. Observed on RTX 4070 Ti: **75.2s cold start** vs **1.9s warm inference**.
- **Safe public CI/CD split:** Syntax and config checks run on GitHub's isolated `ubuntu-latest` runner; the home `self-hosted` runner executes deployments strictly on `push` to `main`.
- **Metrics isolation:** `/metrics` is scraped inside Docker and explicitly blocked (`404`) at the public Nginx proxy.

## Stack

- **Backend & Worker:** Python 3.12, FastAPI, SQLAlchemy, `boto3`, `redis`, `ffmpeg`, `httpx`, `qrcode`
- **Data & Storage:** PostgreSQL 17, Redis 7, RustFS (S3)
- **Local AI:** Ollama (`qwen2.5vl:7b`) with NVIDIA Container Toolkit
- **Edge & Security:** Nginx (dynamic Docker DNS resolver, rate limiting, security headers), Tailscale Funnel (HTTPS)
- **Observability:** Prometheus, Node Exporter, Grafana (provisioned dashboard as code)
- **CI/CD:** GitHub Actions (cloud CI + self-hosted CD)

## Quick Start

```bash
cp .env.example .env
# Set strong secrets in .env (POSTGRES_PASSWORD, SECRET_KEY, RUSTFS_*, GRAFANA_ADMIN_PASSWORD)
docker compose up -d --build
docker compose exec ollama ollama pull qwen2.5vl:7b
```

Local-only admin consoles:
- App: `http://localhost:8080`
- RustFS S3 Console: `http://localhost:9001`
- Prometheus: `http://localhost:9090`
- Grafana (`Plant Ops`): `http://localhost:3000/d/plant-ops-v1`

## Roadmap

- [x] Hardcore Tamagotchi loop (AI species & watering schedule, 48h overdue HP decay, flame streak, printable QR pot tag, graveyard)
- [x] Photo replacement with automatic 3-point AI care tips refresh
- [x] Permanent HTTPS via Tailscale Funnel
- [x] RustFS S3 storage + Redis queue + `ffmpeg` worker
- [x] Local RTX 4070 Ti vision check + immediate video deletion
- [x] Prometheus + Grafana + Node Exporter + dashboard as code (`Plant Ops`)
- [x] GitHub Actions CI/CD (cloud CI checks + self-hosted CD deploy)
- [x] Production hardening (Nginx dynamic DNS, rate limiting, internal `/metrics`, `DEV_MODE=false`)
- [x] Trivy container scanning in CI (48 → 0 HIGH/CRITICAL, enforced with `--exit-code 1`) + daily Postgres backups to RustFS S3 with verified restore test
- [ ] GPU temperature / VRAM metrics in Grafana (`nvidia_gpu_exporter`)
- [ ] Browser Web Push alerts when watering is overdue
- [ ] Kubernetes (`k3s`) + Helm chart migration
