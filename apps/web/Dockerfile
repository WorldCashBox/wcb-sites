FROM node:24-bookworm-slim AS dependencies

WORKDIR /app
COPY package.json package-lock.json ./
COPY vendor ./vendor
RUN npm ci || npm install

FROM node:24-bookworm-slim AS builder

WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_PUBLIC_APP_ENV=production \
    NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=0
ARG NEXT_PUBLIC_OFFICE_URL=https://office.worldcashbox.ru
ENV NEXT_PUBLIC_OFFICE_URL=${NEXT_PUBLIC_OFFICE_URL}
ARG NEXT_PUBLIC_HUB_URL=https://hub.worldcashbox.ru
ENV NEXT_PUBLIC_HUB_URL=${NEXT_PUBLIC_HUB_URL}

COPY --from=dependencies /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:24-bookworm-slim AS runtime

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3051 \
    SITES_API_ORIGIN=http://api:8000

WORKDIR /app
RUN groupadd --gid 10001 sites \
    && useradd --uid 10001 --gid sites --no-create-home --shell /usr/sbin/nologin sites

COPY --from=builder --chown=10001:10001 /app/.next/standalone ./
COPY --from=builder --chown=10001:10001 /app/.next/static ./.next/static
COPY --from=builder --chown=10001:10001 /app/public ./public

USER 10001:10001

EXPOSE 3051

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=4 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3051/').then(r=>{if(!r.ok)process.exit(1)}).catch(()=>process.exit(1))"]

CMD ["node", "server.js"]
