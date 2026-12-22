# Isolated candidate; never attach the original production storage.
FROM qdrant/qdrant:v1.20.4@sha256:82ffd84c4e2fff9634e7d2ef1e48c17f397585e0f96e6d90362b95c89d8e6439
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade libc-bin libc6 libzstd1 login.defs passwd \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc6)" ge '2.41-12+deb13u6' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc-bin)" ge '2.41-12+deb13u6' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libzstd1)" ge '1.5.7+dfsg-1+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' login.defs)" ge '1:4.17.5-0+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' passwd)" ge '1:4.17.5-0+deb13u1' \
    && rm -rf /var/lib/apt/lists/*
# Vendor-supported override: Converra only uses the collection API.
ENV QDRANT__SERVICE__STATIC_CONTENT_DIR=/dev/null
