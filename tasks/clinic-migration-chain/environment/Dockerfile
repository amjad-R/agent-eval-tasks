# Pin by digest before building:
#   docker buildx imagetools inspect python:3.12-slim
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux asciinema \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1

COPY clinic/ /opt/clinic/
COPY clinic-2026-11-20.db /var/backups/clinic/clinic-2026-11-20.db

RUN chmod 755 /opt/clinic/migrate \
    && chmod 644 /opt/clinic/schema.lock \
    && useradd --create-home agent \
    && chown -R agent:agent /opt/clinic/migrations /var/backups/clinic

WORKDIR /opt/clinic
