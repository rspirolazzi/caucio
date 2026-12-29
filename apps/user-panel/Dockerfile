FROM node:22-slim AS builder

WORKDIR /app
ENV CI=1 EXPO_NO_TELEMETRY=1
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build:web

FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --chmod=755 config.sh /docker-entrypoint.d/40-config.sh
COPY --from=builder /app/dist/web /usr/share/nginx/html
EXPOSE 8080
