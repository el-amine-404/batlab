# camclips (docs/cameras.md, "Watching and clips"): the page, built with Node, and the
# server on a slim Python with Debian's ffmpeg and Intel's VAAPI driver (the
# iGPU encodes). The base images are pinned in compose/versions.env, where
# Renovate keeps them current: a newer Python image also brings newer tzdata,
# which is how Morocco's clock changes reach camclips.
ARG BASE_IMAGE
ARG NODE_IMAGE

FROM ${NODE_IMAGE} AS page
WORKDIR /batlab/compose/camclips/app/frontend
COPY --from=ui . /batlab/lib/batlab-ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund --loglevel=error
COPY frontend/ ./
RUN npm run build

FROM ${BASE_IMAGE} AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Intel's full driver is in Debian's non-free: the free one can't encode
# H.264 on lab2's 8th-generation chip except in low-power mode.
RUN sed -i 's/^Components: main$/Components: main non-free non-free-firmware/' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg intel-media-va-driver-non-free tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/camclips
COPY backend/requirements.txt ./
RUN python -m venv .venv \
 && .venv/bin/pip install --require-hashes -r requirements.txt
COPY backend/camclips ./camclips
COPY --from=common batlab_common /opt/batlab-common/batlab_common
COPY --from=page /batlab/compose/camclips/app/frontend/dist ./static
RUN .venv/bin/python -m compileall -q camclips /opt/batlab-common

ENV CAMCLIPS_STATIC=/opt/camclips/static \
    PYTHONPATH=/opt/camclips:/opt/batlab-common \
    PATH=/opt/camclips/.venv/bin:$PATH
RUN printf '#!/bin/sh\nexec env PYTHONPATH=/opt/camclips:/opt/batlab-common /opt/camclips/.venv/bin/python -m camclips.admin "$@"\n' \
      > /usr/local/bin/admin && chmod 755 /usr/local/bin/admin
USER 1000:1000
EXPOSE 8860
ENTRYPOINT ["/opt/camclips/.venv/bin/python", "-m", "camclips"]

# The tests, against the image as built: camclips' (ffmpeg's part on the
# CPU), and batlab-common's of the accounts it runs on. A failing test fails
# the build, so `make up` never deploys it.
FROM app AS tested
COPY --chown=1000:1000 backend/tests /tmp/camclips-tests/tests
COPY --from=common --chown=1000:1000 tests /tmp/camclips-tests/common
RUN cd /tmp/camclips-tests \
 && { { HOME=/tmp CAMCLIPS_DVR_HOST=dvr.invalid python -m unittest discover -s tests \
        && HOME=/tmp python -m unittest discover -s common -p "test_[ae]*.py"; } \
      > log 2>&1 || { tail -n 80 log; exit 1; }; } \
 && grep -E "^(Ran|OK)" log && touch passed

FROM app
COPY --from=tested /tmp/camclips-tests/passed /opt/camclips/.tests-passed
