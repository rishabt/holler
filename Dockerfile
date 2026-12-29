FROM python:3.13-slim-trixie

RUN apt-get update \
 && apt-get install -y --no-install-recommends git gh nodejs npm ca-certificates tini \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g @anthropic-ai/claude-code

RUN useradd --create-home --uid 1000 holler \
 && mkdir /repos /data && chown holler /repos /data

WORKDIR /app
COPY holler ./holler

USER holler
# Lets git push over HTTPS using GH_TOKEN.
RUN git config --global credential.https://github.com.helper '!gh auth git-credential'

ENV HOLLER_HOST=0.0.0.0 HOLLER_DATA=/data HOLLER_REPO_DIR=/repos PYTHONUNBUFFERED=1
EXPOSE 8787
ENTRYPOINT ["tini", "--", "python", "-m", "holler"]
CMD ["/config/holler.toml"]
