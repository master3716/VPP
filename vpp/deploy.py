"""Dockerfile and docker compose file for web apps."""

from . import backend


def generate(app):
    out, t = app.out, app.prog.targets
    cpp = "backend" in t and any(v["language"] == "cpp" for _, _, v in backend.computes(app))
    has_b, has_w = "backend" in t, "web-ui" in t
    b = app.loc("backend") if has_b else None
    w = app.loc("web-ui") if has_w else None
    f = out.file("Dockerfile")
    f.w("# vpp-passed.json exists only after 'vpp build' let this program through.\nFROM busybox:1.37 AS gate\nCOPY vpp-passed.json /\n", b or w)
    if has_w:
        f.w("FROM node:22-slim AS web\nWORKDIR /web\nCOPY web/package.json web/package-lock.json ./\nRUN npm ci --ignore-scripts\n"
            "COPY web/ ./\nRUN npm run build\n", w)
    if has_b:
        f.w("FROM rust:1-slim-bookworm AS server\nWORKDIR /server\nCOPY backend/ ./\n" + ("RUN apt-get update && apt-get install -y --no-install-recommends g++\n" if cpp else "") + "RUN cargo build --release --locked\n\n"
            "FROM debian:bookworm-slim\nRUN apt-get update && apt-get install -y --no-install-recommends ca-certificates" + (" libstdc++6" if cpp else "") + " && rm -rf /var/lib/apt/lists/*\n"
            "COPY --from=server /server/target/release/server /usr/local/bin/server", b)
        if has_w:
            f.w("COPY --from=web /web/dist /web\nENV WEB_DIR=/web", w)
        f.w("COPY --from=gate /vpp-passed.json /vpp-passed.json", b)
        f.w(f'USER 10001\nENV PORT={app.port}\nEXPOSE {app.port}\nCMD ["server"]', b)
    else:
        f.w("FROM nginxinc/nginx-unprivileged:1.27-alpine\nCOPY --from=gate /vpp-passed.json /vpp-passed.json\nCOPY --from=web /web/dist /usr/share/nginx/html\nEXPOSE 8080", w)
    first = b or w
    out.file(".dockerignore").w("**/node_modules\n**/dist\n**/target\nhelm\nhost\ntui", first)
    if not has_b:
        return
    f = out.file("compose.yaml")
    f.w("# For trying the app on your own computer: docker compose up --build\nservices:\n  app:\n    build: .\n    ports:\n"
        f'      - "127.0.0.1:{app.port}:{app.port}"', b)
    if app.pg or app.mq:
        f.w("    environment:", b)
    if app.pg:
        f.w("      DATABASE_URL: postgres://app:local-only@postgres:5432/app", app.pg.loc)
    if app.mq:
        f.w("      RABBITMQ_URL: amqp://app:local-only@rabbitmq:5672/%2f", app.mq.loc)
    if app.pg or app.mq:
        f.w("    depends_on:", b)
    if app.pg:
        f.w("      postgres:\n        condition: service_healthy", app.pg.loc)
    if app.mq:
        f.w("      rabbitmq:\n        condition: service_healthy", app.mq.loc)
    if app.pg:
        f.w("  postgres:\n    image: postgres:17\n    ports:\n      - \"127.0.0.1:55432:5432\"\n    environment:\n      POSTGRES_USER: app\n      POSTGRES_PASSWORD: local-only\n"
            "      POSTGRES_DB: app\n    volumes:\n      - postgres:/var/lib/postgresql/data\n    healthcheck:\n"
            '      test: ["CMD", "pg_isready", "-U", "app"]\n      interval: 2s\n      retries: 30', app.pg.loc)
    if app.mq:
        f.w("  rabbitmq:\n    image: rabbitmq:4\n    ports:\n      - \"127.0.0.1:55672:5672\"\n    environment:\n      RABBITMQ_DEFAULT_USER: app\n      RABBITMQ_DEFAULT_PASS: local-only\n"
            '    healthcheck:\n      test: ["CMD", "rabbitmq-diagnostics", "-q", "ping"]\n      interval: 5s\n      retries: 30', app.mq.loc)
    if app.pg:
        f.w("volumes:\n  postgres:", app.pg.loc)
