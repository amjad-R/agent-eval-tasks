# Verifier image. Test dependencies are installed here, at build time, with
# exact versions. test.sh must not download anything.
# Pin by digest before building:
#   docker buildx imagetools inspect rust:1.97-slim
FROM rust:1.97-slim@sha256:8e8cf8f7fd54a2d23d5a743b3a03f56e26b6c774276c33fa0595111704ebb15c

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages pytest==8.4.1 pytest-json-ctrf==0.3.5

COPY . /tests/

RUN mkdir -p /logs/verifier /srv/fieldlog \
    && tar -xzf /tests/fixtures.tar.gz -C /tests \
    && rm /tests/fixtures.tar.gz \
    && chmod 700 /tests

ENV PYTHONPATH= PYTHONDONTWRITEBYTECODE=1

WORKDIR /tests
