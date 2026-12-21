FROM node:22.16.0-alpine AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_GATEWAY_API_URL=/api/v1 VITE_ANSWERS_ENABLED=1 VITE_TASK06_LONG_ANSWER=1
RUN npm run build
FROM nginx:1.28.0-alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY infrastructure/nginx/production.conf /etc/nginx/conf.d/default.conf
