# Redis 7.2.17 remains on the tested protocol family and storage format.
FROM redis:7.2.17-alpine3.22@sha256:2f66de68111e64c3927859f158f8e666066dae2b97d9f82770a6f37a5aa1c335
# BusyBox: CVE-2026-124747/140044/38754. OpenSSL: CVE-2026-107494/124709.
RUN apk add --no-cache 'busybox>=1.37.0-r24' 'busybox-binsh>=1.37.0-r24' 'ssl_client>=1.37.0-r24' 'libcrypto3>=3.5.10-r0' 'libssl3>=3.5.10-r0'
