# SalStar 웹 (Next.js) 운영 이미지
# 빌드: docker build -t salstar-web --build-arg NEXT_PUBLIC_API_URL=https://salstar.app \
#         --build-arg NEXT_PUBLIC_SITE_URL=https://salstar.app web
# NEXT_PUBLIC_* 값은 빌드할 때 JS 묶음에 들어가므로, 주소가 바뀌면 이미지를 다시 빌드해야 합니다.

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-alpine AS build
WORKDIR /app
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ARG NEXT_PUBLIC_SITE_URL=http://localhost:3000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL \
    NEXT_OUTPUT=standalone \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine AS run
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
# standalone 묶음에는 서버와 필요한 node_modules(미리보기 글꼴 포함)만 들어 있습니다.
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:3000/manifest.webmanifest || exit 1
CMD ["node", "server.js"]
