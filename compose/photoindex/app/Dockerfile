# photoindex (compose/photoindex/README.md): the photo library's index, on a
# slim Python with exiftool. The base image is pinned in compose/versions.env,
# where Renovate keeps it current; compose passes it in.
ARG BASE_IMAGE

FROM ${BASE_IMAGE} AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends libimage-exiftool-perl ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/photoindex
COPY requirements.txt ./
RUN python -m venv .venv \
 && .venv/bin/pip install --require-hashes -r requirements.txt
COPY photoindex ./photoindex
# batlab's shared code (lib/batlab-common), handed in by compose as the build
# context "common": the notifications.
COPY --from=common batlab_common /opt/batlab-common/batlab_common
RUN .venv/bin/python -m compileall -q photoindex /opt/batlab-common

ENV PHOTOINDEX_CONFIG_DIR=/config \
    PYTHONPATH=/opt/photoindex:/opt/batlab-common \
    PATH=/opt/photoindex/.venv/bin:$PATH
RUN printf '#!/bin/sh\nexec env PYTHONPATH=/opt/photoindex:/opt/batlab-common /opt/photoindex/.venv/bin/python -m photoindex "$@"\n' \
      > /usr/local/bin/photoindex && chmod 755 /usr/local/bin/photoindex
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
