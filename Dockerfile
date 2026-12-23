FROM node:22-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/home/node \
    ANIME_JP_VIDEOS=/videos \
    ANIME_JP_CACHE=/cache

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates \
      ffmpeg \
      fonts-noto-cjk \
      fzf \
      mpv \
      python3 \
      python3-venv \
      tini \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g --ignore-scripts webtorrent-cli@6.0.1 \
 && (cd /usr/local/lib/node_modules/webtorrent-cli && npm rebuild node-datachannel) \
 && npm cache clean --force

WORKDIR /tmp/build

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir . jimaku-dl ffsubsync \
 && rm -rf /tmp/build /root/.cache /home/node/.cache \
 && mkdir -p /videos /cache \
 && chown node:node /videos /cache

ENV PATH="/opt/venv/bin:${PATH}"

WORKDIR /home/node

USER node

ENTRYPOINT ["tini", "--", "anime-jp"]
