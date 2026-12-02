# Pin by digest before building:
#   docker buildx imagetools inspect python:3.12-slim
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN apt-get update \
    && apt-get install -y --no-install-recommends git tmux asciinema \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1

COPY pnk-token /usr/local/bin/pnk-token
COPY relay-repo.tar.gz /tmp/relay-repo.tar.gz

RUN chmod 755 /usr/local/bin/pnk-token \
    && useradd --create-home agent \
    && mkdir -p /work \
    && tar -xzf /tmp/relay-repo.tar.gz -C /work \
    && rm /tmp/relay-repo.tar.gz \
    && chown -R agent:agent /work

WORKDIR /work/relay
