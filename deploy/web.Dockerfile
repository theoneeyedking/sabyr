# Веб-версия приложения + Caddy. Сборка на сервере не требует Node: всё внутри образа.
FROM node:22-slim AS build
WORKDIR /app
COPY mobile/package.json mobile/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY mobile/ ./
# API и WebSocket — на том же домене, что и страница
ENV EXPO_PUBLIC_API_URL=origin
ARG EXPO_PUBLIC_BANK_PHONE=""
ENV EXPO_PUBLIC_BANK_PHONE=${EXPO_PUBLIC_BANK_PHONE}
RUN npx expo export --platform web && node scripts/postbuild-web.js dist

FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
