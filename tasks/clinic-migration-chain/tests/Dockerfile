# Verifier image. Test dependencies are installed here, at build time, with
# exact versions. test.sh must not download anything.
# Pin by digest before building:
#   docker buildx imagetools inspect python:3.12-slim
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN pip install --no-cache-dir pytest==8.4.1 pytest-json-ctrf==0.3.5

COPY . /tests/

RUN mkdir -p /grader /opt/clinic/migrations /logs/verifier \
    && tar -xzf /tests/clinic-fixtures.tar.gz -C /tests \
    && rm /tests/clinic-fixtures.tar.gz \
    && cp /tests/fixtures/migrate /grader/migrate \
    && chmod 755 /grader /grader/migrate \
    && chmod 700 /tests

ENV PYTHONPATH= PYTHONDONTWRITEBYTECODE=1

WORKDIR /tests
