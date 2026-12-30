"""Puts an app online on one server: HTTPS, the database, and backups. Everything is in the folder host/."""
import re

from . import app as A
from .parser import VppError

NEEDED = {"SMTP_URL": "Your mail server, such as smtps://name:password@smtp.example.com", "GOOGLE_CLIENT_ID": "From https://console.cloud.google.com/apis/credentials",
          "GOOGLE_CLIENT_SECRET": "From the same page"}


def settings(app):
    """What only the owner of the app can know: [(name, why, the line that needs it)]"""
    out = [("SMTP_URL", app.mail.loc)] if app.mail else []
    out += [("GOOGLE_CLIENT_ID", app.google.loc), ("GOOGLE_CLIENT_SECRET", app.google.loc)] if app.google else []
    return [(n, NEEDED[n], loc) for n, loc in out]


def backup_of(s):
    """(seconds between backups, how many to keep)"""
    b = s.mod("backup") if s.head != "backup" else s
    keep = s.mod("keep")
    gap = A.seconds(b.args[0])
    if gap < 3600:
        raise VppError("make a backup at most once an hour", b.loc)
    return gap, keep.args[0] if keep else 7


def generate(app):
    out, start, b = app.out, app.loc("host"), app.block("host")
    if "backend" not in app.prog.targets:
        raise VppError("host needs a backend in this script", start, "a website without one is plain files, which any web host can serve")
    domain, backup = app.one(b, "domain"), app.one(b, "backup")
    if not domain:
        raise VppError("host needs a domain", start, 'domain("tasks.example.com")')
    name = domain.args[0]
    if not re.fullmatch(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]", name):
        raise VppError(f"{name!r} is not a domain", domain.loc, "write it without https://, such as tasks.example.com")
    if backup and not app.pg:
        raise VppError("this app stores nothing, so there is nothing to back up", backup.loc)
    dl, need = domain.loc, settings(app)
    f = out.file("host/compose.yaml")
    f.w(f"# Started by start.sh, which also writes the passwords to .env.\nname: {A.slug(app.prog.name)}\nservices:\n  app:\n    build: ..\n    restart: unless-stopped\n    environment:", start)
    f.w("      APP_URL: https://${SITE}\n      TRUST_PROXY: \"1\"", dl)
    if app.pg:
        f.w("      DATABASE_URL: postgres://app:${POSTGRES_PASSWORD}@postgres:5432/app", app.pg.loc)
    if app.mq:
        f.w("      RABBITMQ_URL: amqp://app:${RABBITMQ_PASSWORD}@rabbitmq:5672/%2f", app.mq.loc)
    for n, _, loc in need:
        f.w(f"      {n}: ${{{n}}}", loc)
    f.w(f"""    healthcheck:
      test: ["CMD", "bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/{app.port} && printf 'GET /ready HTTP/1.0\\\\r\\\\n\\\\r\\\\n' >&3 && head -n 1 <&3 | grep -q 200"]
      interval: 5s
      retries: 24
    logging: &logs
      driver: json-file
      options: {{max-size: 10m, max-file: "5"}}""", start)
    if app.pg or app.mq:
        f.w("    depends_on:", start)
    for n, x in (("postgres", app.pg), ("rabbitmq", app.mq)):
        if x:
            f.w(f"      {n}:\n        condition: service_healthy", x.loc)
    f.w("""  web:
    image: caddy:2
    restart: unless-stopped
    ports: ["80:80", "443:443", "443:443/udp"]
    environment:
      SITE: ${SITE}
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - certificates:/data
    depends_on: [app]
    logging: *logs""", dl)
    if app.pg:
        f.w("""  postgres:
    image: postgres:17
    restart: unless-stopped
    environment:
      POSTGRES_USER: app
      POSTGRES_DB: app
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - postgres:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "app"]
      interval: 3s
      retries: 40
    logging: *logs""", app.pg.loc)
    if app.mq:
        f.w("""  rabbitmq:
    image: rabbitmq:4
    hostname: rabbitmq
    restart: unless-stopped
    environment:
      RABBITMQ_DEFAULT_USER: app
      RABBITMQ_DEFAULT_PASS: ${RABBITMQ_PASSWORD}
    volumes:
      - rabbitmq:/var/lib/rabbitmq
    healthcheck:
      test: ["CMD", "rabbitmq-diagnostics", "-q", "check_port_connectivity"]
      interval: 5s
      timeout: 20s
      retries: 40
    logging: *logs""", app.mq.loc)
    if backup:
        gap, keep = backup_of(backup)
        out.runtime("host/backup.sh", "host/backup.sh", [backup.loc], "backups", KEEP=str(keep), GAP=str(gap))
        f.w("""  backup:
    image: postgres:17
    restart: unless-stopped
    command: ["sh", "/backup.sh"]
    environment:
      PGHOST: postgres
      PGUSER: app
      PGDATABASE: app
      PGPASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - ./backup.sh:/backup.sh:ro
      - ./backups:/backups
    depends_on:
      postgres:
        condition: service_healthy
    logging: *logs""", backup.loc)
        out.decide(backup.loc, f"Backups are in host/backups on the same server, and the newest {keep} are kept. Copy them to another place too.")
    elif app.pg:
        out.decide(start, "There are no backups. Add one with backup(1 day) under with host.")
    f.w("volumes:\n  certificates:", dl)
    for n, x in (("postgres", app.pg), ("rabbitmq", app.mq)):
        if x:
            f.w(f"  {n}:", x.loc)
    out.file("host/Caddyfile").w("{$SITE} {\n\tencode zstd gzip\n\theader Strict-Transport-Security \"max-age=31536000\"\n\treverse_proxy app:" + str(app.port) + "\n}", dl)
    out.decide(dl, f"HTTPS certificates come from Let's Encrypt by themselves. {name} has to point to the server first.")
    passwords = [n for n, x in (("POSTGRES_PASSWORD", app.pg), ("RABBITMQ_PASSWORD", app.mq)) if x]
    g = out.file("host/start.sh")
    g.w("""#!/bin/sh
# Starts the app, or updates it. Run it again after every change.
set -eu
cd "$(dirname "$0")"
stop() { echo "error: $1" >&2; exit 1; }
docker compose version > /dev/null 2>&1 || stop "Docker is not here, or not running for this user. Get it from https://docs.docker.com/engine/install"
[ -f ../vpp-passed.json ] || stop "this program has not passed. Run 'vpp build' first"
random() { od -An -tx1 -N24 /dev/urandom | tr -d ' \\n'; }
if [ ! -f .env ]; then
  (umask 077; {
    echo "# Secrets of this server. Keep a copy somewhere safe, and out of git."
    echo "SITE=%s\"""" % name, dl)
    for n in passwords:
        g.w(f'    echo "{n}=$(random)"', app.pg.loc if n[0] == "P" else app.mq.loc)
    g.w("  } > .env)\nfi", dl)
    if need:
        g.w("missing=", need[0][2])
        for n, why, loc in need:
            g.w(f"grep -q '^{n}=' .env || printf '# %s\\n%s=\\n' {A.json.dumps(why)} {n} >> .env\ngrep -q '^{n}=.' .env || missing=\"$missing {n}\"", loc)
        g.w('[ -z "$missing" ] || stop "fill in$missing in $PWD/.env, then run this again. Put a value with a \\$ in single quotes"', need[0][2])
    if backup:
        g.w("""mkdir -p backups && chmod 700 backups
if [ -n "$(docker compose ps --status running --quiet backup 2> /dev/null)" ]; then
  echo "Making a backup before the update…"
  docker compose exec -T backup sh /backup.sh now
fi""", backup.loc)
    g.w("""docker compose build app
if ! docker compose up --detach --remove-orphans --wait; then
  docker compose logs --tail 40 app
  stop "it did not start. The reason is above"
fi
docker image prune --force --filter label=com.docker.compose.project=%s > /dev/null
echo "Running at https://$(sed -n 's/^SITE=//p' .env)"\n""".rstrip("\n").replace("%s", A.slug(app.prog.name)), start)
    if backup:
        out.file("host/restore.sh").w("""#!/bin/sh
# Puts a backup back: ./restore.sh backups/2026-12-30-030000.dump
set -eu
file="${1:?name a file, such as $(ls "$(dirname "$0")"/backups/*.dump 2> /dev/null | tail -n 1)}"
[ -f "$file" ] || { echo "error: there is no $file" >&2; exit 1; }
if [ "${2:-}" != --yes ]; then
  printf 'This replaces everything in the database with %s. The data of now is saved first. Type restore to go on: ' "$file"
  read -r said
  [ "$said" = restore ] || { echo "Nothing was changed."; exit 1; }
fi
here="$(cd "$(dirname "$0")" && pwd)"
case "$(cd "$(dirname "$file")" && pwd)" in "$here/backups") ;; *) cp "$file" "$here/backups/" ;; esac
cd "$here"
docker compose exec -T backup sh /backup.sh restore "$(basename "$file")"
docker compose restart app
docker compose up --detach --wait
echo "Done.\"""", backup.loc)
