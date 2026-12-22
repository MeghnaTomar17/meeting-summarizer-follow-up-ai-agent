# Rebuild only the upstream gosu 1.20 privilege-drop helper with supported Go.
# Source: https://github.com/tianon/gosu/commit/29b939aa5bd4dc588af765b8248f6e39150d2565
# Toolchain and platform checksums: https://go.dev/dl/
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS gosu-build
ARG TARGETARCH
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl git; \
    case "$TARGETARCH" in \
        amd64) sha=625e6b3f7170876645a980a9c5813c1bba8b3182ba2d06f002b8dcbb599b9f1f ;; \
        arm64) sha=f9d17b1a3568a74cf5ff519f43de64dd6b90460fb0fc875324b3df8aba991428 ;; \
        *) exit 1 ;; \
    esac; \
    curl -fsSL --retry 3 "https://go.dev/dl/go1.26.12.linux-${TARGETARCH}.tar.gz" -o /tmp/go.tar.gz; \
    echo "$sha  /tmp/go.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/go.tar.gz -C /usr/local; \
    git clone --depth 1 --branch 1.20 https://github.com/tianon/gosu.git /src; \
    test "$(git -C /src rev-parse HEAD)" = 29b939aa5bd4dc588af765b8248f6e39150d2565
ENV PATH=/usr/local/go/bin:$PATH GOTOOLCHAIN=local CGO_ENABLED=0 GOSUMDB=sum.golang.org
WORKDIR /src
RUN set -eux; \
    go version; \
    go mod download; \
    go mod verify; \
    go build -mod=readonly -trimpath -buildvcs=true -o /gosu .; \
    go version -m /gosu > /tmp/gosu-build.txt; \
    cat /tmp/gosu-build.txt; \
    grep -Eq ': go1\.26\.12$' /tmp/gosu-build.txt; \
    grep -Fq 'vcs.revision=29b939aa5bd4dc588af765b8248f6e39150d2565' /tmp/gosu-build.txt; \
    grep -Eq 'github.com/moby/sys/user[[:space:]]+v0\.4\.1[[:space:]]' /tmp/gosu-build.txt; \
    grep -Eq 'golang.org/x/sys[[:space:]]+v0\.1\.0[[:space:]]' /tmp/gosu-build.txt; \
    test -z "$(git status --porcelain)"

# Same PostgreSQL major/minor; exact upstream image passed all 63 integrations.
FROM postgres:16.16-alpine3.25@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93
# CVE-2026-124747; retain shell/entrypoint and update only the affected packages.
# Require a complete fresh index fetch; do not infer patch availability offline.
RUN set -eux; \
    (apk update || apk update || apk update); \
    apk add 'busybox>=1.38.0-r12' 'busybox-binsh>=1.38.0-r12' 'ssl_client>=1.38.0-r12'; \
    apk --no-network policy busybox busybox-binsh ssl_client; \
    rm -rf /var/cache/apk/*
COPY --from=gosu-build --chmod=0755 /gosu /usr/local/bin/gosu
# Ensure the replacement retains privilege dropping and command exit behavior.
RUN set -eux; \
    test "$(gosu postgres id -u)" = "$(id -u postgres)"; \
    test "$(gosu postgres id -g)" = "$(id -g postgres)"; \
    rc=0; gosu postgres sh -c 'exit 37' || rc=$?; test "$rc" = 37
