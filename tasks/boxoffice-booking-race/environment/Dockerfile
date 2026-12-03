# Pin by digest before building:
#   docker buildx imagetools inspect golang:1.24-bookworm
FROM golang:1.24-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac

RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux asciinema \
    && rm -rf /var/lib/apt/lists/*

ENV GOFLAGS=-mod=mod GOPROXY=off GOTOOLCHAIN=local

COPY boxoffice/ /srv/boxoffice/

RUN useradd --create-home agent \
    && chown -R agent:agent /srv/boxoffice

WORKDIR /srv/boxoffice
