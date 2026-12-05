# Pin by digest before building:
#   docker buildx imagetools inspect rust:1.97-slim
FROM rust:1.97-slim@sha256:8e8cf8f7fd54a2d23d5a743b3a03f56e26b6c774276c33fa0595111704ebb15c

RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux asciinema \
    && rm -rf /var/lib/apt/lists/*

ENV CARGO_NET_OFFLINE=true

COPY fieldlog.tar.gz /tmp/fieldlog.tar.gz

RUN useradd --create-home agent \
    && tar -xzf /tmp/fieldlog.tar.gz -C /srv \
    && rm /tmp/fieldlog.tar.gz \
    && chown -R agent:agent /srv/fieldlog

WORKDIR /srv/fieldlog
