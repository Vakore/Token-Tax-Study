# Fully reproducible environment (alternative to WSL/VM setup). Works with Docker Desktop on
# Windows (WSL2 backend), Linux and macOS.
#   docker build -t tokentax .
#   docker run --rm -it -v "$PWD/data:/work/data" -v "$PWD/results:/work/results" tokentax bash scripts/run_pilot.sh
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends sudo ca-certificates git curl && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY . /work
RUN bash setup/install_wsl.sh && rm -rf /var/lib/apt/lists/*
ENV PATH="/work/.venv/bin:/work/tools/bin:/work/tools/node/node_modules/.bin:${PATH}"
CMD ["bash"]
