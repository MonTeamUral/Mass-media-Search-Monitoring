FROM node:20-alpine AS build

WORKDIR /build

# зависимости отдельным слоем, чтобы при правке кода они не скачивались заново
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

# Готовая сборка отдаётся nginx на порту 80. Снаружи к нему ходит Caddy (infra/caddy/Caddyfile),
# он же отправляет /api и /mcp на backend.
FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /build/dist /usr/share/nginx/html

EXPOSE 80
