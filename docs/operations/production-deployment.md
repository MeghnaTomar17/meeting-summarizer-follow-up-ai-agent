# Converra production deployment (single Linux VM)

This is a separate, manually approved deployment. The local Compose and Task 06 workflows are unchanged. No cloud resources are created by these scripts.

## Architecture and prerequisites

Use a dedicated x86-64 Linux VM (initial target 4 vCPU, 16 GiB RAM and at least 40–60 GiB usable disk, subject to measured load and approved credits). Previous local observations documented approximately 3.1 GiB generation residency and 1.2 GiB embedding residency, excluding transient context and process memory; these are local estimates, not cloud capacity measurements. One Nginx container serves the same-origin static React build plus HTTPS Gateway API; only TCP 80/443 are published. Gateway has OAuth egress. Database, Redis, Qdrant, Ollama and all other application services are private; Ollama has separate model-registry egress. Six named volumes store PostgreSQL, Redis, Qdrant, Ollama models, the shared generation lock, and separately mounted Linux parity evidence (read-only for inference services). There is one solo late-ack Celery consumer and one paced outbox dispatcher. Do not add replicas without reviewing queue and OAuth state semantics.

Production images use explicit version tags, the checked-in npm lockfile and pinned direct Python requirements. Tags are not immutable registry digests; resolve and record trusted image digests and current security-patch availability on the approved VM before public release. Use the same reviewed versions; never silently substitute an Ollama version. Linux image availability and runtime parity are separate acceptance gates. Existing PostgreSQL/Qdrant version compatibility is preserved, but upstream patch/support and vulnerability review remains necessary before public exposure.

## Owner-controlled setup

1. In Azure for Students (or other approved free allocation), verify the exact VM SKU, region, disk, IP, egress and monthly credit cost. Use a budget/alerts and spending protection; do not upgrade to paid or remove limits. Azure resource deallocation stops compute billing but disks/IP may still consume credits. Stop if credits are insufficient. Do not expose database/model ports in the NSG. Restrict SSH to your own IP and SSH public-key authentication. Allow inbound HTTP/HTTPS only after approval.
2. On the dedicated Ubuntu VM install Docker Engine and the Compose v2 plugin from the official Docker repository using the current administrator-approved Docker installation procedure. Check `docker version`, `docker compose version`, `free -h`, `df -h`. Install OS prerequisites on the approved Ubuntu VM with `sudo apt-get update && sudo apt-get install -y ca-certificates curl git python3 openssl certbot`. Use the official Docker Ubuntu Engine repository instructions at https://docs.docker.com/engine/install/ubuntu/ for the supported Engine and Compose installation. Docker-group membership is root-equivalent; restrict it to the deployment operator.
3. Checkout the repository at an **approved committed production release revision**; do not deploy an uncommitted working tree:
   ```bash
   git clone https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent.git
   cd meeting-summarizer-follow-up-ai-agent
   git checkout --detach APPROVED_RELEASE_SHA
   git status --short
   ```
4. After VM approval, add an A record for `converra.meghnatomar.live` to the VM public IP (AAAA only if IPv6 is configured). Wait for DNS propagation. Configure a separate Google OAuth Web application client: authorized JavaScript origin `https://converra.meghnatomar.live` and exact redirect URI `https://converra.meghnatomar.live/google-callback.html`. The same callback supports login and Gmail linking; Gmail API must be enabled, consent screen and test users configured, and restricted/sensitive scope verification addressed as applicable before public use. Request only the existing openid/email and Gmail send scopes. Keep local OAuth credentials separate.
5. Generate fresh deployment credentials. Requires Python 3 and OpenSSL:
   ```bash
   umask 077
   python3 scripts/production-secrets.py
   chmod 600 .env.production.local
   bash scripts/production.sh validate
   ```
   The generated file holds independent DB/Redis passwords, strong JWT secret, three independent RSA key pairs, OAuth secret and Gmail Fernet key. Back it up encrypted outside the repository. Do not rotate the Gmail encryption key without a migration plan; existing OAuth refresh tokens depend on it. Private keys go only to Gateway, AI publication and dispatcher respectively; verification keys are separate. Docker operators can inspect container environment values, so restrict Docker and host access. Never print rendered Compose configuration containing secrets.
6. With DNS/port 80 approved, obtain a certificate using the administrator's approved ACME client (e.g. Certbot standalone before Nginx starts). Place actual files, not broken symlinks, at `/etc/converra/tls/fullchain.pem` and `privkey.pem`, directory root-owned mode 0700, private key mode 0600. Set renewal procedure to copy refreshed files securely and reload Nginx after validation. Example **only after owner approval**:
   ```bash
   sudo certbot certonly --standalone -d converra.meghnatomar.live
   sudo install -d -m 700 /etc/converra/tls
   sudo install -m 644 /etc/letsencrypt/live/converra.meghnatomar.live/fullchain.pem /etc/converra/tls/fullchain.pem
   sudo install -m 600 /etc/letsencrypt/live/converra.meghnatomar.live/privkey.pem /etc/converra/tls/privkey.pem
   ```

## Explicit first startup

```bash
# Confirm Linux amd64 image exists and resolve/record registry digests first.
docker buildx imagetools inspect ollama/ollama:0.40.25
bash scripts/production.sh build
bash scripts/production.sh data
bash scripts/production.sh models
bash scripts/production.sh calibrate
bash scripts/production.sh migrate
bash scripts/production.sh start
bash scripts/production.sh status
```

If any step fails, stop. Do not advance to a later step. Model verification checks version 0.40.25, both full reviewed digests, tokenizer fingerprint, architecture context, a 1024-dimensional synthetic embedding and all actual parity probes. Calibration uses explicit one-token synthetic generation; never run it against active inference clients. The generated Linux parity artifact is isolated in the parity volume, read-only for AI and Celery. Workers refuse mismatched runtime evidence; the startup gate requires all expected scopes. No Windows evidence is used as Linux runtime proof. A missing image, digest mismatch, unsupported debug-render endpoint, or parity discrepancy is a release blocker.

Migration is not part of normal startup. It runs only via an explicit one-shot command; the read-only schema gate checks the actual Alembic head before applications start. Do not run migrations before backup on an existing database.

## Operating the service

```bash
bash scripts/production.sh status
bash scripts/production.sh logs gateway-service ai-service celery-worker outbox-dispatcher
docker stats --no-stream
free -h
df -h
docker system df
bash scripts/production.sh stop
bash scripts/production.sh start
```

Stop closes ingress/publication before allowing the consumer to drain. The solo worker has a 40-minute stop grace; preserve the 1800s processing deadline, 2100s task limit, 2400s lease and 3600s visibility timeout. Avoid forced kills. Queue pacing uses the actual broker database. HTTP health checks and process liveness do not prove job progress; watch outbox/worker logs and queued/active job states. Recovery uses durable events/leases and the existing reconciliation process. The UI uses the existing 1020s answer timeout, Gateway 750s, AI 720s, proxy 1000s; semantic requests still have bounded per-service limits. The one-model/one-parallel Ollama limits constrain model residency; measure CPU, RSS and disk during realistic synthetic workloads before public release. Indexing's signed authorization window remains a known workload constraint; verify it on the actual CPU. No arbitrary model optimization or paid fallback.

### Backups and upgrade/rollback

* Stop ingress, publisher and consumer before a coordinated full backup or upgrade.
* Write a logical PostgreSQL backup to a new private filename outside the checkout:
  ```bash
  mkdir -p "$HOME/converra-backups"
  chmod 700 "$HOME/converra-backups"
  bash scripts/production.sh backup "$HOME/converra-backups/converra-$(date -u +%Y%m%dT%H%M%SZ).dump"
  ```
  Check with `docker compose --env-file .env.production.local -f docker-compose.production.yml exec -T postgres pg_restore --list < BACKUP.dump`. Encrypt and copy off-VM with owner approval. Restore only in a new isolated recovery VM/project and newly created empty PostgreSQL database (never overwrite the existing live DB). Use `pg_restore --exit-on-error --no-owner -U converra -d converra < BACKUP.dump` inside the isolated PostgreSQL container. Verify migration head, ownership and record counts before any controlled cutover.
* Qdrant must match the same PostgreSQL revision. With all app writers stopped, use Qdrant snapshots or a consistent offline backup of the named Qdrant volume (stop Qdrant before copying); include Redis durable AOF and the inference/model volume if required. Restore into a separate project with the same collection identity and verify revision-scoped search. The transcript reconciliation worker is not a complete bulk rebuild of already-completed indexes; do not delete a live collection to attempt rebuilding.
  For a coordinated offline backup on the approved VM, after stopping application writers:
  ```bash
  docker compose --env-file .env.production.local -f docker-compose.production.yml stop qdrant redis
  docker volume inspect converra-production_qdrant_data converra-production_redis_data >/dev/null
  umask 077
  docker run --rm --network none -v converra-production_qdrant_data:/source:ro postgres:16.2-alpine tar -C /source -cf - . > "$HOME/converra-backups/qdrant-$(date -u +%Y%m%dT%H%M%SZ).tar"
  docker run --rm --network none -v converra-production_redis_data:/source:ro postgres:16.2-alpine tar -C /source -cf - . > "$HOME/converra-backups/redis-$(date -u +%Y%m%dT%H%M%SZ).tar"
  ```
  Validate archives using `tar -tf`. On an isolated recovery VM, create and inspect explicitly named **new empty** volumes, then extract the matching archives into those volumes with the corresponding application image/service stopped. Never extract over live production volumes. Start the original data containers again with `bash scripts/production.sh data` before controlled application startup.
* Before an upgrade record exact commit/image identities and take verified backups. Stop applications, checkout approved revision, build, verify runtime, migrate explicitly (if needed), then start. For rollback use the previous release only if schema-compatible; otherwise restore a coordinated backup into isolated recovery infrastructure and cut over with approval. Do not automatically downgrade migrations.
* Keep persistent volumes. Never run volume removal/pruning on production. Revoke OAuth credentials only intentionally and preserve secrets securely.

## Post-deployment acceptance checklist

- Validate TLS chain, HTTP-to-HTTPS redirect, exact hostname and direct deep-link refresh; use only same-origin API requests and verify no localhost API calls.
- Verify Google login, token refresh, logout and owner isolation with two synthetic test accounts. Gmail connection/revocation may be tested with approved accounts, but do not send real email without explicit approval.
- Submit synthetic transcripts; confirm first processing, queue pacing, selective retry, indexing and cleanup. Check no stalled jobs during bounded model execution.
- Verify search and both Intelligence scopes, deterministic and generation paths, abstention, citations, corrected owner/deadline behavior and recipient review.
- Observe RAM, CPU, model residency, queue latency and disk. Validate authorization window against representative transcript sizes. Confirm restart preserves synthetic data and jobs; perform a restore drill on isolated infrastructure.
- Confirm NSG and Docker expose only SSH (restricted), 80/443; no internal port exposure. Confirm no unexpected credentials in frontend assets or access logs.
- Verify GitHub Actions backend/coverage, guarded PostgreSQL, frontend and production image jobs actually pass for the approved commit. This workflow does not deploy anything automatically.

Deployment is conditional on these checks, image availability, fresh Linux parity, owner-approved resource budget and production OAuth/HTTPS setup.
