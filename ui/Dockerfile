# syntax=docker/dockerfile:1
# The replay UI (#29): the React app built with Node, served by Caddy. Built from the repo
# root (it reads ui/, deploy/ and the demo seed), with its own allowlist in
# ui/Dockerfile.dockerignore. Two modes:
#   compose:  VITE_DATA=api       CADDYFILE=compose   (the app, and /v1/* proxied to the API)
#   Railway:  VITE_DATA=snapshot  CADDYFILE=demo      (the app and demo/seed.json, nothing else)
#
# Base images are pinned by digest and at least two weeks old (node 24.22.3-alpine built
# 2026-11-11, caddy 2.11.9-alpine built 2026-11-13). To update: pick tags at least two weeks
# old, check their build dates, and replace both tag and digest.

FROM node:24.22.3-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5 AS build
WORKDIR /app/ui
COPY ui/package.json ui/package-lock.json ui/.npmrc ./
RUN npm ci --no-audit --no-fund
COPY ui/ ./
COPY demo/ /app/demo/
ARG VITE_DATA=api
ENV VITE_DATA=${VITE_DATA}
RUN npm run build

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
ARG CADDYFILE=compose
COPY deploy/Caddyfile.${CADDYFILE} /etc/caddy/Caddyfile
COPY --from=build /app/ui/dist /srv
# A static server needs no root: Caddy's own state goes under /tmp.
ENV XDG_CONFIG_HOME=/tmp/caddy-config XDG_DATA_HOME=/tmp/caddy-data
USER nobody
EXPOSE 8080
