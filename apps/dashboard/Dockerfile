FROM node:22-alpine AS base

# Install pnpm
RUN corepack enable && corepack prepare pnpm@9.15.0 --activate

FROM base AS deps
WORKDIR /app
COPY package.json pnpm-lock.yaml* ./
RUN pnpm install --no-frozen-lockfile --ignore-scripts

FROM base AS builder
WORKDIR /app
ARG NEXT_PUBLIC_AMS_DEMO_MODE=false
ENV NEXT_PUBLIC_AMS_DEMO_MODE=$NEXT_PUBLIC_AMS_DEMO_MODE
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# Remove the dashboard's pnpm-workspace.yaml: it only carries local build-approval
# settings (allowBuilds:) and has no `packages:` field, which makes pnpm abort the
# build with "packages field missing or empty". Not needed in the image (deps were
# installed with --ignore-scripts), so drop it before building.
RUN rm -f pnpm-workspace.yaml
RUN pnpm build

FROM base AS runner
WORKDIR /app
# Bind to all interfaces inside the container so the published port is reachable
# from the Application Gateway subnet; the nsg-app rule restricts who may connect.
ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    NEXT_TELEMETRY_DISABLED=1
# next.config sets outputFileTracingRoot to the monorepo root, so the standalone
# output nests the server under app/ (i.e. /app/app/server.js). Copy the whole
# standalone tree, then place static + public beside that nested server.js.
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./app/.next/static
COPY --from=builder --chown=node:node /app/public ./app/public
# Run unprivileged — compatible with read_only rootfs + tmpfs /tmp in compose.
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD wget -q -T 5 -O /dev/null http://127.0.0.1:3000/ || exit 1
CMD ["node", "app/server.js"]
