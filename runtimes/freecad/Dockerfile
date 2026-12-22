# Runtime for generators that drive FreeCAD (FR-275).
#
# Their CLI runs under this image's Python (click, rich) and starts
# `freecadcmd` for the geometry, which they find on PATH.
#   docker build -f runtimes/freecad/Dockerfile .
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends freecad python3 python3-click python3-rich \
 && rm -rf /var/lib/apt/lists/* \
 && ln -s /usr/bin/python3 /usr/local/bin/python \
 && (command -v freecadcmd || ln -s "$(command -v FreeCADCmd)" /usr/local/bin/freecadcmd)

COPY backend/app/customizer/describe.py /opt/piezario/describe.py

# Unbuffered, so the page shows what a script prints while it runs.
ENV HOME=/tmp XDG_CACHE_HOME=/tmp XDG_CONFIG_HOME=/tmp XDG_DATA_HOME=/tmp QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# The file store's owner, as a real account: FreeCAD crashes on start
# when its uid has no passwd entry.
RUN groupadd -g 10001 piezario && useradd -u 10001 -g 10001 -d /tmp -M -s /usr/sbin/nologin piezario
USER 10001:10001
