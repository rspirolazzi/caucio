FROM node:22-slim AS builder

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build && npm prune --omit=dev

FROM node:22-slim

ENV NODE_ENV=production
ENV PATH=/app/node_modules/.bin:$PATH
WORKDIR /app
RUN groupadd --system app && useradd --system --gid app --home-dir /home/app --create-home app \
  && chown app:app /app
COPY --from=builder --chown=app:app /app/node_modules ./node_modules
# The build is a complete project: it has to be the working directory of Medusa.
COPY --from=builder --chown=app:app /app/.medusa/server ./
USER app
EXPOSE 9000
# exec lets Medusa receive the stop signal and finish what it is doing.
CMD ["sh", "-c", "medusa db:migrate --execute-safe-links && node src/scripts/migrate.js && exec medusa start"]
