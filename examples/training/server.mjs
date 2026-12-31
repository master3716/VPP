// Training: who comes? Plain Node.js with its own SQLite. Start it with: node server.mjs
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { randomBytes, scryptSync, timingSafeEqual, createHash } from "node:crypto";
import { DatabaseSync } from "node:sqlite";

const checking = process.env.VPP_CHECK === "1"; // "vpp check" gets an empty database that is thrown away
const db = new DatabaseSync(checking ? ":memory:" : process.env.DATABASE || "training.db");
db.exec(`PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE, phone TEXT, password TEXT NOT NULL, coach INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS logins (token TEXT PRIMARY KEY, user INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, title TEXT NOT NULL, starts TEXT NOT NULL, place TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','done','cancelled')), version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS answers (id INTEGER PRIMARY KEY, session INTEGER NOT NULL REFERENCES sessions, player INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  coming TEXT NOT NULL CHECK (coming IN ('yes','no')), note TEXT, UNIQUE (session, player));`);

class No extends Error { constructor(status, why) { super(why); this.status = status; } }
const one = (sql, ...v) => db.prepare(sql).get(...v);
const all = (sql, ...v) => db.prepare(sql).all(...v);
const run = (sql, ...v) => db.prepare(sql).run(...v);
const hash = (password, salt = randomBytes(16)) => salt.toString("hex") + ":" + scryptSync(password, salt, 32).toString("hex");
const fits = (password, kept) => { const [salt, h] = kept.split(":"); return timingSafeEqual(scryptSync(password, Buffer.from(salt, "hex"), 32), Buffer.from(h, "hex")); };
const secret = (token) => createHash("sha256").update(token).digest("hex");
const text = (v, what, empty = false) => {
  if (empty && (v === undefined || v === null || v === "")) return null;
  if (typeof v !== "string" || !v.trim() || v.length > 500) throw new No(400, `${what} is missing or too long`);
  return v.trim();
};
const choice = (v, what, of) => { if (!of.includes(v)) throw new No(400, `${what} must be ${of.join(", ")}`); return v; };
const moment = (v) => { if (typeof v !== "string" || Number.isNaN(Date.parse(v))) throw new No(400, "The time is not valid"); return v; };

function addUser(b, coach) {
  const email = text(b.email, "The email address");
  if (!/^\S+@\S+\.\S+$/.test(email)) throw new No(400, "Use an email address");
  if (typeof b.password !== "string" || b.password.length < 8 || b.password.length > 200) throw new No(400, "The password needs 8 letters or more");
  if (one("SELECT 1 FROM users WHERE email = ?", email)) throw new No(409, "This address has an account already");
  return Number(run("INSERT INTO users (name, email, phone, password, coach) VALUES (?, ?, ?, ?, ?)", text(b.name, "The name"), email, text(b.phone, "The phone number", true), hash(b.password), coach ? 1 : 0).lastInsertRowid);
}

if (!one("SELECT 1 FROM users")) {
  const email = process.env.COACH_EMAIL || "coach@example.com", password = process.env.COACH_PASSWORD || randomBytes(9).toString("base64url");
  addUser({ name: "Coach", email, password }, true);
  if (!process.env.COACH_PASSWORD) console.log(`The first coach: ${email} with the password ${password}`);
}

// What someone gets to see of a row.
const person = (me, u) => ({ id: u.id, name: u.name, coach: !!u.coach, ...(me.coach || me.id === u.id ? { email: u.email, phone: u.phone } : {}) });
const answer = (me, a) => ({ id: a.id, session: a.session, player: a.player, coming: a.coming, ...(me.coach || me.id === a.player ? { note: a.note } : {}) });
const coachOnly = (me) => { if (!me.coach) throw new No(403, "Only coaches can do this"); };
const found = (table, id) => one(`SELECT * FROM ${table} WHERE id = ?`, id) ?? (() => { throw new No(404, "It is not here"); })();

const routes = {
  "GET /api/me": (me) => person(me, me),
  "GET /api/users": (me) => all("SELECT * FROM users ORDER BY name").map((u) => person(me, u)),
  "POST /api/users": (me, _, b) => { coachOnly(me); return { id: addUser(b, b.coach === true) }; },
  "PATCH /api/users/:id": (me, id, b) => {
    if (id !== me.id) throw new No(403, "Only they can change this");
    const u = { ...me, ...(b.name !== undefined && { name: text(b.name, "The name") }), ...(b.phone !== undefined && { phone: text(b.phone, "The phone number", true) }) };
    run("UPDATE users SET name = ?, phone = ? WHERE id = ?", u.name, u.phone, id);
    return person(me, u);
  },
  "GET /api/sessions": () => all("SELECT * FROM sessions ORDER BY starts"),
  "GET /api/sessions/:id": (_, id) => found("sessions", id),
  "POST /api/sessions": (me, _, b) => {
    coachOnly(me);
    return found("sessions", run("INSERT INTO sessions (title, starts, place, status) VALUES (?, ?, ?, ?)", text(b.title, "The title"), moment(b.starts), text(b.place, "The place"), choice(b.status ?? "planned", "The status", ["planned", "done", "cancelled"])).lastInsertRowid);
  },
  "PATCH /api/sessions/:id": (me, id, b) => {
    coachOnly(me);
    const s = found("sessions", id);
    if (s.status === "done") throw new No(409, "This session is done, so it stays as it is");
    if (b.version !== undefined && b.version !== s.version) throw new No(409, "Someone else changed this session. Look at it again first");
    const n = { title: b.title === undefined ? s.title : text(b.title, "The title"), starts: b.starts === undefined ? s.starts : moment(b.starts), place: b.place === undefined ? s.place : text(b.place, "The place"),
      status: b.status === undefined ? s.status : choice(b.status, "The status", ["planned", "done", "cancelled"]) };
    run("UPDATE sessions SET title = ?, starts = ?, place = ?, status = ?, version = version + 1 WHERE id = ?", n.title, n.starts, n.place, n.status, id);
    return found("sessions", id);
  },
  "DELETE /api/sessions/:id": (me, id) => {
    coachOnly(me);
    if (found("sessions", id).status === "done") throw new No(409, "This session is done, so it stays as it is");
    if (one("SELECT 1 FROM answers WHERE session = ?", id)) throw new No(409, "People answered already. Cancel the session instead");
    run("DELETE FROM sessions WHERE id = ?", id);
    return {};
  },
  "GET /api/answers": (me) => all("SELECT * FROM answers").map((a) => answer(me, a)),
  "GET /api/answers/:id": (me, id) => answer(me, found("answers", id)),
  "POST /api/answers": (me, _, b) => {
    found("sessions", Number(b.session));
    if (one("SELECT 1 FROM answers WHERE session = ? AND player = ?", b.session, me.id)) throw new No(409, "You answered already. Change your answer instead");
    return answer(me, found("answers", run("INSERT INTO answers (session, player, coming, note) VALUES (?, ?, ?, ?)", b.session, me.id, choice(b.coming, "The answer", ["yes", "no"]), text(b.note, "The note", true)).lastInsertRowid));
  },
  "PATCH /api/answers/:id": (me, id, b) => {
    const a = found("answers", id);
    if (a.player !== me.id) throw new No(403, "Only they can change this");
    run("UPDATE answers SET coming = ?, note = ? WHERE id = ?", b.coming === undefined ? a.coming : choice(b.coming, "The answer", ["yes", "no"]), b.note === undefined ? a.note : text(b.note, "The note", true), id);
    return answer(me, found("answers", id));
  },
  "DELETE /api/answers/:id": (me, id) => {
    if (found("answers", id).player !== me.id) throw new No(403, "Only they can change this");
    run("DELETE FROM answers WHERE id = ?", id);
    return {};
  },
};

const tries = new Map(); // failed sign-ins of one address in this minute
function login(b, res, from) {
  const now = Math.floor(Date.now() / 60000), t = tries.get(from);
  if (!checking && t?.at === now && t.n >= 10) throw new No(429, "Too many tries. Wait a minute");
  const u = typeof b.email === "string" ? one("SELECT * FROM users WHERE email = ?", b.email) : null;
  if (!u || typeof b.password !== "string" || !fits(b.password, u.password)) {
    tries.set(from, { at: now, n: t?.at === now ? t.n + 1 : 1 });
    throw new No(401, "The address or the password is wrong");
  }
  const token = randomBytes(24).toString("hex");
  run("DELETE FROM logins WHERE until < ?", Date.now());
  run("INSERT INTO logins VALUES (?, ?, ?)", secret(token), u.id, Date.now() + 30 * 86400e3);
  res.setHeader("Set-Cookie", `session=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${30 * 86400}${checking || process.env.HTTP ? "" : "; Secure"}`);
  return person(u, u);
}

async function body(req) {
  let s = "";
  for await (const c of req) { s += c; if (s.length > 50_000) throw new No(413, "This is too long"); }
  try { const o = s ? JSON.parse(s) : {}; if (o && typeof o === "object" && !Array.isArray(o)) return o; } catch {}
  throw new No(400, "This is not valid JSON");
}

const page = readFileSync(new URL("public/index.html", import.meta.url));
createServer(async (req, res) => {
  const send = (status, o) => { res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" }); res.end(JSON.stringify(o)); };
  try {
    const path = req.url.split("?")[0];
    if (req.method === "GET" && path === "/") { res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "X-Frame-Options": "DENY" }); return res.end(page); }
    if (req.method !== "GET" && !(req.headers["content-type"] ?? "").startsWith("application/json") && req.method !== "DELETE") throw new No(415, "Send JSON"); // other websites cannot do that
    const token = /(?:^|; )session=([0-9a-f]{48})/.exec(req.headers.cookie ?? "")?.[1];
    if (req.method === "POST" && path === "/api/login") return send(200, login(await body(req), res, req.socket.remoteAddress));
    if (req.method === "POST" && path === "/api/logout") { if (token) run("DELETE FROM logins WHERE token = ?", secret(token)); return send(200, {}); }
    const [, name, id] = /^(\/api\/\w+)(?:\/(\d{1,12}))?$/.exec(path) ?? [];
    const route = routes[`${req.method} ${name}${id ? "/:id" : ""}`];
    if (!route) throw new No(404, "It is not here");
    const me = token && one("SELECT users.* FROM logins JOIN users ON users.id = user WHERE token = ? AND until > ?", secret(token), Date.now());
    if (!me) throw new No(401, "Sign in first");
    send(200, route(me, Number(id), req.method === "GET" || req.method === "DELETE" ? {} : await body(req)));
  } catch (e) {
    if (!(e instanceof No)) console.error(e);
    send(e.status ?? 500, { error: e instanceof No ? e.message : "Something went wrong" });
  }
}).listen(Number(process.env.PORT) || 3000, () => console.log(`Training is on http://localhost:${process.env.PORT || 3000}`));
