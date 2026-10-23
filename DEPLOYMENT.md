# Deploying Compretest (production)

One server, one domain, Docker Compose. nginx terminates HTTPS and routes:

```
browser ─443─▶ nginx ─┬─ /api/*           ▶ backend  (FastAPI; "/api" prefix stripped)
                      ├─ WebSocket upgrade ▶ backend  (/live/ws/*, /ws/admin)
                      └─ everything else   ▶ frontend (Next.js)
backend ─▶ compretest-db (PostgreSQL 17)   backend ─▶ redis
```

## 1. Server prerequisites
- Ubuntu 22.04/24.04, **4 GB RAM minimum (8 GB better) + 2 GB swap**, 20 GB disk. The backend image is large (PyTorch, InsightFace, Ultralytics) – the first build takes 10–20 min.
- Docker Engine + Compose plugin: `curl -fsSL https://get.docker.com | sh`
- DNS **A record** `compretest.zeekerstech.com → <server IP>`; ports **80 and 443** open (`ufw allow 80,443/tcp && ufw allow OpenSSH && ufw enable`). Do **not** open 5432 / 6379 / 8000 / 3000.

## 2. Get the code and configure
```bash
git clone https://github.com/Zeekers-Technology-Solutions-Pvt-Ltd/compretest.git
cd compretest
cp .env.example .env
nano .env
```
Fill in at least: `DOMAIN`, `PUBLIC_URL`, `FRONTEND_URL`, `ALLOWED_ORIGINS`, `POSTGRES_PASSWORD`, `SECRET_KEY`, `FACE_EMBEDDING_KEY`, `SUPERADMIN_*`, and (for AI chat) `GEMINI_API_KEY`.
Generate secrets with `openssl rand -hex 32`. The backend **refuses to start** in production if `SECRET_KEY` is the default/short or `ALLOWED_ORIGINS` is `*`.

## 3. HTTPS certificate (first time only)
```bash
mkdir -p certbot/conf certbot/www
docker run --rm -p 80:80 -v "$PWD/certbot/conf:/etc/letsencrypt" certbot/certbot \
  certonly --standalone -d compretest.zeekerstech.com --email you@example.com --agree-tos --no-eff-email
```
Renewal (cron, e.g. `0 3 * * 1`):
```bash
cd /path/to/compretest && docker run --rm -v "$PWD/certbot/conf:/etc/letsencrypt" -v "$PWD/certbot/www:/var/www/certbot" \
  certbot/certbot renew --webroot -w /var/www/certbot && docker compose exec nginx nginx -s reload
```

## 4. Start
```bash
docker compose up -d --build
docker compose ps                      # all services healthy
docker compose logs -f backend         # watch the bootstrap: DB reachable → schema → super admin
curl -s https://compretest.zeekerstech.com/api/health/ready   # {"status":"ok","database":"ok","redis":"ok"}
```
On every start the backend waits for Postgres, brings the schema up to date, and (if `SEED_SUPERADMIN=true`) creates the super admin from `SUPERADMIN_*`. It never overwrites an existing user's password.

Log in at `https://<domain>/login`, **change the admin password** (Account page), then optionally set `SEED_SUPERADMIN=false`.

## 5. Database schema – IMPORTANT
`alembic/` is gitignored, so a fresh clone has **no migrations**. Until you commit them, a new database gets its tables created directly from the SQLAlchemy models (safe, idempotent, fine for a brand-new install). For real upgrades later, commit your local migrations:
1. Remove `alembic/` and `alembic.ini` from `.gitignore`.
2. Make sure `alembic.ini` has **no hard-coded database URL/password** (`env.py` should read `DATABASE_URL`).
3. `git add alembic alembic.ini && git commit`. From then on the container runs `alembic upgrade head` automatically.

If you create tables via models first and adopt Alembic later, run `docker compose exec backend alembic stamp head` once.

## 6. Moving existing data (optional)
```bash
# from the old database (Aiven / local):
pg_dump --no-owner --no-acl -Fc "postgresql://USER:PASS@HOST:PORT/quiz?sslmode=require" -f quiz.dump
# into the new one:
docker compose cp quiz.dump compretest-db:/tmp/quiz.dump
docker compose exec compretest-db sh -c 'pg_restore --no-owner --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/quiz.dump'
```
Uploaded files (`exam_papers`, evidence images) live in the `appdata` volume (`/data` in the backend container).

## 7. Operations
| Task | Command |
|---|---|
| Update to latest code | `git pull && docker compose up -d --build` |
| Logs | `docker compose logs -f --tail=200 backend frontend nginx` |
| Restart one service | `docker compose restart backend` |
| Admin check | `docker compose exec backend python -m app.seed.check_admin` |
| Remove unwanted catalog tests | `docker compose exec backend python -m app.seed.purge_catalog_tests --title-like NEET` (add `--yes` to delete) |
| DB shell | `docker compose exec compretest-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'` |

**Backups (daily cron):**
```bash
docker compose exec -T compretest-db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > /backups/compretest-$(date +%F).dump
# keep 14 days:  find /backups -name 'compretest-*.dump' -mtime +14 -delete
```
Also back up the `appdata` volume (uploaded papers/evidence).

## 8. Security checklist
- [ ] `.env` is **not** in git; file mode `chmod 600 .env`.
- [ ] Any password/token ever pasted into chat, tickets or commits is revoked/rotated (GitHub tokens, DB passwords).
- [ ] Strong, unique `POSTGRES_PASSWORD` (not a short test value) and `SECRET_KEY`.
- [ ] Super admin password changed after first login.
- [ ] `ALLOWED_ORIGINS` = your domain only.
- [ ] Only ports 22/80/443 reachable from the internet.
- [ ] Backups tested by restoring once.

## 9. Variations
- **Separate API domain** (e.g. the existing `backend.zeekerstech.com` nginx config): build the frontend with `NEXT_PUBLIC_API_URL=https://backend.zeekerstech.com` and add the frontend origin to `ALLOWED_ORIGINS`.
- **Managed Postgres:** drop the `compretest-db` service, set `DATABASE_URL` directly (add `?sslmode=require` if the provider needs TLS).

## 10. Troubleshooting
| Symptom | Likely cause / fix |
|---|---|
| Backend exits immediately, "Unsafe production configuration" | Set a real `SECRET_KEY` and `ALLOWED_ORIGINS` in `.env` |
| nginx won't start | Certificate missing – run step 3; check `DOMAIN` matches the cert |
| 502 Bad Gateway | `docker compose ps` – backend/frontend not healthy yet; read their logs |
| Login says "Backend server unreachable" | nginx `/api/` route or backend down: `curl https://<domain>/api/health` |
| Live monitor / live quiz won't connect | WebSocket upgrade blocked by another proxy/CDN in front – enable WebSockets |
| AI chat errors | `GEMINI_API_KEY` missing in `.env` |
| Camera Detector "Setup needed" | Should be Ready in Docker (weights are in the image). Check `docker compose exec backend python -c "import ultralytics, cv2"` |
| CORS error in browser | Origin not listed in `ALLOWED_ORIGINS` |
