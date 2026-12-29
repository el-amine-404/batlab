# photoindex (compose/photoindex/README.md): the photo library's index and its
# dashboard: the page, built with Node, and the server on a slim Python with
# exiftool, ffmpeg and Intel's VAAPI driver (the copies of videos a browser
# can play). The base images are pinned in compose/versions.env, where
# Renovate keeps them current; compose passes them in.
ARG BASE_IMAGE
ARG NODE_IMAGE

FROM ${NODE_IMAGE} AS page
WORKDIR /page
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund --loglevel=error
COPY frontend/ ./
RUN npm run build

FROM ${BASE_IMAGE} AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends libimage-exiftool-perl ffmpeg \
      $(if [ "$(dpkg --print-architecture)" = amd64 ]; then echo intel-media-va-driver; fi) \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/photoindex
COPY requirements.txt ./
RUN python -m venv .venv \
 && .venv/bin/pip install --require-hashes -r requirements.txt
COPY photoindex ./photoindex
# batlab's shared code (lib/batlab-common), handed in by compose as the build
# context "common": the accounts, the sign-in and the notifications.
COPY --from=common batlab_common /opt/batlab-common/batlab_common
COPY --from=page /page/dist ./static
RUN .venv/bin/python -m compileall -q photoindex /opt/batlab-common

ENV PHOTOINDEX_CONFIG_DIR=/config \
    PHOTOINDEX_STATIC=/opt/photoindex/static \
    PYTHONPATH=/opt/photoindex:/opt/batlab-common \
    PATH=/opt/photoindex/.venv/bin:$PATH
RUN printf '#!/bin/sh\nexec env PYTHONPATH=/opt/photoindex:/opt/batlab-common /opt/photoindex/.venv/bin/python -m photoindex "$@"\n' \
      > /usr/local/bin/photoindex && chmod 755 /usr/local/bin/photoindex
# `docker exec photoindex admin …`: the dashboard's people and API keys (photoindex/admin.py), the same
# command in every app.
RUN printf '#!/bin/sh\nexec env PYTHONPATH=/opt/photoindex:/opt/batlab-common /opt/photoindex/.venv/bin/python -m photoindex.admin "$@"\n' \
      > /usr/local/bin/admin && chmod 755 /usr/local/bin/admin
USER 1000:1000
EXPOSE 8080
# The lowest normal disk priority (best effort, 7) and a lower CPU priority. Not
# "idle": the library shares its disk with Frigate, which writes all the time,
# so idle got the disk at 33 MB/s (2026-12-26).
ENTRYPOINT ["ionice", "-c2", "-n7", "nice", "-n", "10", "/opt/photoindex/.venv/bin/python", "-m", "photoindex"]
CMD ["serve"]

# The tests, against the image as built. A failing test fails the build, so
# `make up` never deploys it. The image keeps none of them, only the mark.
FROM app AS tested
COPY --chown=1000:1000 tests /tmp/photoindex-tests/tests
RUN cd /tmp/photoindex-tests \
 && { HOME=/tmp PHOTOINDEX_NOTIFY=0 python -W error::ResourceWarning -m unittest discover -s tests > log 2>&1 \
      || { tail -n 80 log; exit 1; }; } \
 && grep -E "^(Ran|OK)" log && touch passed

FROM app
COPY --from=tested /tmp/photoindex-tests/passed /opt/photoindex/.tests-passed
