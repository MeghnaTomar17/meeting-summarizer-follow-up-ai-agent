# Same PostgreSQL major/minor; exact upstream image passed all 63 integrations.
FROM postgres:16.16-alpine3.25@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93
# CVE-2026-124747; retain shell/entrypoint and update only the affected packages.
RUN apk add --no-cache 'busybox>=1.38.0-r12' 'busybox-binsh>=1.38.0-r12' 'ssl_client>=1.38.0-r12'
