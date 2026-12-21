# Runtime for build123d / trimesh generators (FR-275).
#
# Built from the repository root so the introspection script comes from
# the backend tree:  docker build -f runtimes/cad-py312/Dockerfile .
# Adding a library here is a platform release: generators cannot install
# anything themselves, since a run has no network.
FROM python:3.12-slim-bookworm

# OCC needs a few X/GL libraries even when nothing is ever drawn.
# fontconfig and the fonts are for scripts whose default is an installed
# family ("Ubuntu", "DejaVu Sans") rather than a catalog font file; the
# Ubuntu font is in Debian's non-free section.
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglu1-mesa libxrender1 libxext6 libfontconfig1 \
      fontconfig fonts-dejavu-core fonts-ubuntu \
 && rm -f /etc/fonts/conf.d/05-reset-dirs-sample.conf \
 && rm -rf /var/lib/apt/lists/*

COPY runtimes/cad-py312/requirements.txt /opt/piezario/requirements.txt
RUN pip install --no-cache-dir -r /opt/piezario/requirements.txt

COPY backend/app/customizer/describe.py /opt/piezario/describe.py

# Scripts run as an unprivileged user with a read-only root filesystem;
# anything that wants a cache or a home gets /tmp.
# Unbuffered, so the page shows what a script prints while it runs.
ENV HOME=/tmp MPLCONFIGDIR=/tmp XDG_CACHE_HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# The file store's owner, as a real account: FreeCAD crashes on start
# when its uid has no passwd entry.
RUN groupadd -g 10001 piezario && useradd -u 10001 -g 10001 -d /tmp -M -s /usr/sbin/nologin piezario
USER 10001:10001
