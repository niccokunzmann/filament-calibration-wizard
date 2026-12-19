# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# syntax=docker/dockerfile:1
# Not Alpine: CadQuery's OpenCascade (cadquery-ocp) only has glibc (manylinux) builds.
# Debian 13 (trixie) has PrusaSlicer 2.9 as a package.
# Build context "gcode-audit": the gcode-audit source (compose.yaml points it at ../gcode-audit).
ARG PYTHON=3.12

FROM python:${PYTHON}-slim-trixie AS build
RUN pip install --no-cache-dir uv==0.9.*
COPY --from=gcode-audit pyproject.toml README.md /src/gcode-audit/
COPY --from=gcode-audit LICENSES /src/gcode-audit/LICENSES
COPY --from=gcode-audit src /src/gcode-audit/src
COPY pyproject.toml README.md /src/app/
COPY LICENSES /src/app/LICENSES
COPY src /src/app/src
# CadQuery pulls in a viewer (trame), numba and scipy that generating the test parts never imports
# (checked: tests/test_print.py runs every test print without them). About 350 MB less.
RUN uv venv /opt/venv && VIRTUAL_ENV=/opt/venv uv pip install --no-cache /src/gcode-audit /src/app \
 && VIRTUAL_ENV=/opt/venv uv pip uninstall trame trame-client trame-common trame-components trame-server trame-vtk trame-vuetify \
      wslink aiohttp numba llvmlite scipy matplotlib contourpy cycler kiwisolver Pygments \
 && find /opt/venv -name '__pycache__' -prune -exec rm -rf {} + \
 && rm -rf /opt/venv/lib/python*/site-packages/*/tests

FROM python:${PYTHON}-slim-trixie AS app
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends prusa-slicer libgl1 libglu1-mesa libxrender1 libxext6 libxcursor1 libxft2 libxinerama1 \
 && rm -rf /var/lib/apt/lists/* /usr/share/doc/* /usr/share/locale/*
COPY --from=build /opt/venv /opt/venv
RUN useradd --uid 1000 --create-home wizard && mkdir /data && chown wizard /data
USER wizard
ENV PATH=/opt/venv/bin:$PATH FCW_DATA=/data FCW_HOST=0.0.0.0 FCW_PORT=8000 PYTHONUNBUFFERED=1
EXPOSE 8000
VOLUME /data
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["fc-wizard"]

# docker build --target test .   runs the tests, including every test print through PrusaSlicer
FROM app AS test
USER root
RUN /usr/local/bin/python -m pip --python /opt/venv/bin/python install --no-cache-dir pytest httpx
COPY tests /src/tests
COPY --from=gcode-audit tests /src/gcode-audit-tests
WORKDIR /src
USER wizard
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests", "/src/gcode-audit-tests"]
