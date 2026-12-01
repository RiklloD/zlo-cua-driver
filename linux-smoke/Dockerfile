# Throwaway arm64 (or x86_64) X11 desktop for smoke-testing a published Linux
# engine package: Xvfb, a D-Bus session, the AT-SPI bus and one GTK app.
# Used by linux-smoke/run.sh; not part of the release.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
      xvfb x11-utils dbus dbus-x11 at-spi2-core libxkbcommon0 \
      gnome-calculator python3 unzip ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /smoke
