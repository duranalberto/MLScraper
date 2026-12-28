FROM python:3.14.5-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=America/Mexico_City \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    HISTFILE=/commandhistory/.zsh_history

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        default-mysql-client \
        fd-find \
        git \
        jq \
        less \
        libatomic1 \
        openssh-client \
        procps \
        ripgrep \
        tzdata \
        zsh \
    && ln -fs /usr/share/zoneinfo/${TZ} /etc/localtime \
    && dpkg-reconfigure -f noninteractive tzdata \
    && ln -sf /usr/bin/fdfind /usr/local/bin/fd \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 --shell /usr/bin/zsh dev \
    && mkdir -p /commandhistory /workspaces/MLScraper /ms-playwright \
    && chown -R dev:dev /commandhistory /workspaces/MLScraper /ms-playwright \
    && git config --system --add safe.directory /workspaces/MLScraper

WORKDIR /workspaces/MLScraper

COPY requirements.txt requirements-dev.txt ./

RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt \
    && python -m playwright install --only-shell --with-deps chromium \
    && chmod -R a+rX /ms-playwright \
    && rm -rf /var/lib/apt/lists/*

USER dev
