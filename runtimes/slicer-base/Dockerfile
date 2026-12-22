# The libraries a slicer's AppImage links against (FR-301, FR-318).
#
# The slicer itself is not in the image. An admin installs versions from
# the web: the worker unpacks each release into the file store, and a
# slice Job mounts the active version read-only at /slicer. So upgrading
# a slicer is not a platform release, and this image changes only when a
# new version needs a library the old ones did not.
#
# Nothing is drawn: the command line slices without a display, and skips
# the plate thumbnails it would render with OpenGL.
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libgl1 libegl1 libglu1-mesa libgtk-3-0t64 libwebkit2gtk-4.1-0 \
      libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 libsecret-1-0 \
      locales ca-certificates \
 && sed -i 's/^# *en_US.UTF-8/en_US.UTF-8/' /etc/locale.gen && locale-gen \
 && rm -rf /var/lib/apt/lists/*

# Runs as an unprivileged user with a read-only root filesystem; the
# slicer's config and caches go to /tmp.
ENV HOME=/tmp XDG_CACHE_HOME=/tmp XDG_CONFIG_HOME=/tmp LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
RUN useradd --uid 10001 --home-dir /tmp --no-create-home --shell /usr/sbin/nologin piezario
USER 10001
