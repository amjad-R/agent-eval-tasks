# Pin by digest before building:
#   docker buildx imagetools inspect node:22-bookworm-slim
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux asciinema \
    && rm -rf /var/lib/apt/lists/*

COPY payouts/ /opt/payouts/

RUN useradd --create-home agent \
    && chown -R agent:agent /opt/payouts

WORKDIR /opt/payouts
