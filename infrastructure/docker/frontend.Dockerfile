FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_GATEWAY_API_URL=/api/v1 VITE_ANSWERS_ENABLED=1 VITE_TASK06_LONG_ANSWER=1
RUN npm run build
# The slim Alpine runtime passed TLS, SPA, callback and health routing in run 50884559094.
FROM nginx:1.30.9-alpine3.24-slim@sha256:2192246648c6f5e77d39051cc572201eca0eb006a4bad0347eeab4768415b682
RUN apk upgrade --no-cache && apk add --no-cache curl && nginx -v && curl --version
COPY --from=build /app/dist /usr/share/nginx/html
COPY infrastructure/nginx/production.conf /etc/nginx/conf.d/default.conf
