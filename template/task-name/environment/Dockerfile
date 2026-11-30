# Pin the base image by digest so the task builds the same way every time:
#   docker buildx imagetools inspect ubuntu:24.04
FROM ubuntu:24.04@sha256:REPLACE_WITH_DIGEST

# Install the tools and copy the starting files the agent needs.
# Never copy tests/, solution/ or controls/ into this image.
# If the task ships a git repository, remove its .git directory unless the
# history is part of the task.

WORKDIR /app

# The agent works as an unprivileged user (see [agent].user in task.toml).
RUN useradd --create-home agent && chown -R agent:agent /app
