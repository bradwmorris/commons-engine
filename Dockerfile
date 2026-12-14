FROM rust:1.98-slim-bookworm AS builder
WORKDIR /app
COPY Cargo.* ./
COPY src src
RUN cargo build --locked --release -j 2 && cp target/release/covey /covey && rm -rf target /usr/local/cargo/registry
FROM debian:bookworm-slim
COPY --from=builder /covey /usr/local/bin/
USER 65534
CMD ["covey"]
