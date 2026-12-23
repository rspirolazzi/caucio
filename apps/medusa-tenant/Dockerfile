FROM node:22-slim AS builder

WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install
COPY . .
RUN npm run build

FROM node:22-slim

ENV NODE_ENV=production
WORKDIR /app
RUN groupadd --system app && useradd --system --gid app --home-dir /home/app --create-home app
COPY --from=builder --chown=app:app /app ./
USER app
EXPOSE 9000
CMD ["sh", "-c", "npx medusa db:migrate && npm run start"]
