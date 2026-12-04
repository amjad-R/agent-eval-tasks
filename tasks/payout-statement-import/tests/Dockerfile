# Verifier image. Test dependencies are installed here, at build time, with
# exact versions. test.sh must not download anything.
# Pin by digest before building:
#   docker buildx imagetools inspect node:22-bookworm-slim
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages pytest==8.4.1 pytest-json-ctrf==0.3.5

COPY . /tests/

RUN mkdir -p /logs/verifier /opt/payouts \
    && tar -xzf /tests/fixtures.tar.gz -C /tests \
    && rm /tests/fixtures.tar.gz \
    && chmod 700 /tests

ENV PYTHONPATH= PYTHONDONTWRITEBYTECODE=1

WORKDIR /tests
