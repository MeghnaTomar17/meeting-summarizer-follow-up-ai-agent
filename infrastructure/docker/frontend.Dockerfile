FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_GATEWAY_API_URL=/api/v1 VITE_ANSWERS_ENABLED=1 VITE_TASK06_LONG_ANSWER=1
RUN npm run build
FROM nginx:1.30.9@sha256:3508df23153424cf64ca32ea1a575548c3a3d0a5e4c9172f4f08f7226f548f13
# Converra serves static assets and proxies HTTP; it does not use XSLT or
# image transformation. Remove those optional modules and vulnerable XML library.
RUN apt-get update && apt-get upgrade -y \
    && apt-get purge -y nginx-module-xslt nginx-module-image-filter libxml2 \
    && apt-get install -y --no-install-recommends curl \
    && test "$(dpkg-query -W -f='${db:Status-Status}' libxml2 2>/dev/null || true)" != installed \
    && nginx -v && curl --version \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /app/dist /usr/share/nginx/html
COPY infrastructure/nginx/production.conf /etc/nginx/conf.d/default.conf
