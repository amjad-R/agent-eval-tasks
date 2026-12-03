# Verifier image. Test dependencies are installed here, at build time, with
# exact versions. test.sh must not download anything.
# Pin by digest before building:
#   docker buildx imagetools inspect golang:1.24-bookworm
FROM golang:1.24-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages pytest==8.4.1 pytest-json-ctrf==0.3.5

COPY . /tests/

RUN mkdir -p /logs/verifier /srv/boxoffice/booking \
    && chmod 700 /tests

ENV PYTHONPATH= PYTHONDONTWRITEBYTECODE=1

WORKDIR /tests
