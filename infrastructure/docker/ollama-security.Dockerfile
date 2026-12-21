# Separate candidate only. Do not deploy until Linux model/tokenizer parity passes.
# The Ollama binary version and model data are unchanged by this OS package fix.
FROM ollama/ollama:0.40.25@sha256:d77166071334b4e4f1047054cbf9492e444b2d34dcd4b4dea571ef3aeeed896d
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade login passwd \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' login)" ge '1:4.13+dfsg1-4ubuntu3.4' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' passwd)" ge '1:4.13+dfsg1-4ubuntu3.4' \
    && rm -rf /var/lib/apt/lists/*
