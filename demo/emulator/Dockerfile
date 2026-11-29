# The AWS emulator (github.com/aws/aws-emulator, CC0-1.0; vendor/ Apache-2.0) built from source, trimmed to the services
# Kartaa uses (trim.py), for ./demo.sh emulator and the practice Terraform apply (docs/AWS_EMULATOR.md, D-075).
# AWS publishes no image we could find, and the full source build wants ~100 GB, so we build ~120 of its ~450 crates.
# The first build takes a long time (about 2.5 hours on 4 cores), ~30 GB of Docker disk and at least 14 GB of memory for
# Docker: building the router crate peaked at 13.2 GB in our test build. On Windows, give WSL that much in .wslconfig
# (memory=16GB) or the build is killed. Later starts reuse the built image.
# Pinned to one emulator commit so every machine runs the same emulator. To move it, change EMULATOR_COMMIT and rerun
# the smoke test and the practice apply.
FROM rust:1.100-bookworm@sha256:75d26c23c24cc6ea1cdabf0714a6bff8fd7bf3248716043fd7ae86dac7f41b94 AS build
ARG EMULATOR_COMMIT=96996ff548d771d992d512709b10ef647dc44007
RUN apt-get update && apt-get install -y --no-install-recommends python3 clang && rm -rf /var/lib/apt/lists/*
# One commit, no history (about 1.6 GB of sources).
RUN git init -q /src && cd /src \
 && git remote add origin https://github.com/aws/aws-emulator.git \
 && git fetch -q --depth 1 origin "$EMULATOR_COMMIT" && git checkout -q FETCH_HEAD
COPY trim.py /tools/trim.py
RUN python3 -I /tools/trim.py /src
WORKDIR /src
# The router crate only registers the services; optimising it buys nothing and costs memory, so it is built at opt-level 0.
RUN cargo build --release -p aws-emulator-router --config 'profile.release.package.aws-emulator-router.opt-level=0'

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/aws-emulator /usr/local/bin/aws-emulator
# Usage reporting to AWS is on by default in the emulator; we always turn it off (D-075).
ENV EMULATOR_TELEMETRY=off
EXPOSE 9297
ENTRYPOINT ["aws-emulator"]
CMD ["--telemetry", "off", "--auth", "off", "--bind", "0.0.0.0"]
