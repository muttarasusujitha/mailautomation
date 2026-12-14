FROM mcr.microsoft.com/playwright/python:v1.55.0-noble
WORKDIR /app
COPY microservices/shared /app/shared
COPY microservices/services/meet-bot-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Used only for the one-time, localhost-only Google login screen.  The normal
# service never exposes VNC or noVNC.
RUN apt-get update && apt-get install -y --no-install-recommends x11vnc novnc websockify espeak-ng \
    && rm -rf /var/lib/apt/lists/*
COPY microservices/services/meet-bot-service/app ./app
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
ENV DISPLAY=:99
HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010', timeout=3)" || exit 1
# The Playwright base image's xvfb-run waits indefinitely for a readiness
# signal that its bundled Xvfb does not emit. Start Xvfb directly, then exec
# the health server / bot process so the container can become healthy.
# Docker can retain stale X and Chromium singleton locks after recreating this
# single-owner service. Remove only those runtime markers; preserve the saved
# Google profile data and cookies across deployments.
CMD ["sh", "-c", "rm -f /tmp/.X99-lock /tmp/.X11-unix/X99 /data/chrome-profile/SingletonLock /data/chrome-profile/SingletonCookie /data/chrome-profile/SingletonSocket && Xvfb :99 -screen 0 1280x1024x24 -nolisten tcp & exec python -m app.main"]
