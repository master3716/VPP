// Fixed components that ship with the V++ compiler.
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

// ---- types ----
export type Row = { id: number } & Record<string, unknown>;
export interface Field {
  name: string;
  label: string;
  type: string;
  required: boolean;
  options?: string[];
  initial?: string | number | boolean | (string | number)[];
  /** What a list holds. In a form its value is JSON text. */
  item?: string;
  choices?: string[];
  link?: { api: string; label: string };
}
export interface Model {
  name: string;
  api: string;
  title: string;
  searchable: boolean;
  fields: Field[];
  guard?: { kind: string; field?: string; api?: string };
}
export interface PageInfo {
  path: string;
  title: string;
  group?: string;
  hidden?: boolean;
  isPrivate?: boolean;
  guest?: boolean;
  forAdmins?: boolean;
  view: () => ReactNode;
}
export interface Entry { path: string; id: string; title: string; text: string }
export type Look = { look?: string; line?: string };

// ---- talking to the server ----
export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}
export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Cannot reach the server", 0);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok || data === null) throw new ApiError(data?.error ?? `The server answered ${res.status}`, res.status);
  return data as T;
}
export const changed = (path: string) => window.dispatchEvent(new CustomEvent("vpp:changed", { detail: path }));

export function useApi<T>(path: string | null, watch: string, live = false) {
  const [state, set] = useState<{ data?: T; error?: ApiError }>({});
  const [turn, again] = useState(0);
  useEffect(() => {
    if (!path) return;
    let on = true;
    api<T>(path).then((data) => on && set({ data }), (error: ApiError) => on && set({ error }));
    return () => { on = false; };
  }, [path, turn]);
  useEffect(() => {
    // Counts and route values can depend on any row, so every change reloads them.
    const f = (e: Event) => { if (!watch || (e as CustomEvent).detail === watch) again((n) => n + 1); };
    window.addEventListener("vpp:changed", f);
    const t = live ? window.setInterval(() => again((n) => n + 1), 5000) : 0;
    return () => { window.removeEventListener("vpp:changed", f); window.clearInterval(t); };
  }, [watch, live]);
  return state;
}

// ---- pages ----
export interface Site {
  name: string; pages: PageInfo[]; hash: boolean; auth: boolean; roles?: boolean; layout: "top" | "side" | "docs"; index?: Entry[]; themes?: "dark" | "light"; themeIcons?: ReactNode[]; source?: { to: string; label: string; icon: ReactNode }; logo?: string; signIn?: (p: { mode: "login" | "register" }) => ReactNode;
}
export type User = { id: number; email: string } | null | undefined;
/** What the signed-in person may change. The server checks every change again, so this only decides which buttons show. */
export type May = { admin: boolean; rows: Record<string, number[]> };
export const nothing: May = { admin: false, rows: {} };
export const Ctx = createContext<{ site: Site; path: string; go: (to: string) => void; user: User; setUser: (u: User) => void; may?: May } | null>(null);
export function allowed(may: May | undefined, { guard, api }: Model, action: "create" | "update" | "delete", row?: Row) {
  if (!guard || may?.admin) return true;
  if (!may) return false;
  if (guard.kind === "admins") return action === "update" && !!row && (may.rows[api] ?? []).includes(row.id);
  if (guard.kind === "follows") return !!row && (may.rows[guard.api!] ?? []).includes(Number(row[guard.field!]));
  return false;
}
export const useApp = () => useContext(Ctx)!;
// Static sites keep the page in the part after #, as plain words, so any host can serve them.
export const toHash = (to: string) => {
  const [path, part] = to.split("#");
  return "#" + path.slice(1).replaceAll("/", "--") + (part ? "---" + part : "");
};
export const fromHash = (hash: string) => {
  const [path, part] = hash.replace(/^#\/?/, "").split(/---(.*)/s);
  return "/" + path.replaceAll("--", "/") + (part ? "#" + part : "");
};
export const isOutside = (to: string) => /^[a-z]+:/i.test(to);

export function A({ to, children, className, current, label }: { to: string; children: ReactNode; className?: string; current?: boolean; label?: string }) {
  const { site, go } = useApp();
  if (isOutside(to)) return <a className={className} href={to} target="_blank" rel="noreferrer" title={label} aria-label={label}>{children}</a>;
  return (
    <a className={className} title={label} aria-label={label} href={site.hash ? toHash(to) : to} aria-current={current ? "page" : undefined}
      onClick={(e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) { e.preventDefault(); go(to); } }}>{children}</a>
  );
}

export function Site(site: Site) {
  const read = useCallback(() => (site.hash ? fromHash(window.location.hash) : window.location.pathname + window.location.hash), [site.hash]);
  const [place, setPlace] = useState(read);
  const [path, part] = place.split("#");
  const [user, setUser] = useState<User>(site.auth ? undefined : null);
  const [menu, setMenu] = useState(false);
  const [may, setMay] = useState<May>();
  useEffect(() => {
    if (!site.roles || user === undefined) return;
    if (!user) { setMay(nothing); return; }
    let on = true;
    const load = () => { api<May>("/api/auth/may").then((m) => on && setMay(m), () => on && setMay(nothing)); };
    load();
    // Someone may have become an admin while this page was open.
    window.addEventListener("focus", load);
    return () => { on = false; window.removeEventListener("focus", load); };
  }, [site.roles, user]);
  useEffect(() => {
    const f = () => { setPlace(read()); setMenu(false); };
    window.addEventListener("popstate", f);
    window.addEventListener("hashchange", f);
    if (site.auth) api<User>("/api/auth/me").then(setUser, () => setUser(null));
    return () => { window.removeEventListener("popstate", f); window.removeEventListener("hashchange", f); };
  }, [read, site.auth]);
  const go = (to: string) => {
    if (site.hash) window.location.hash = toHash(to);
    else window.history.pushState(null, "", to);
    setPlace(to); setMenu(false);
    const target = to.split("#")[1];
    if (target) document.getElementById(target)?.scrollIntoView(); else window.scrollTo(0, 0);
  };
  useEffect(() => { if (part) document.getElementById(part)?.scrollIntoView(); }, [path, part, user]);
  const page = site.pages.find((p) => p.path === path);
  useEffect(() => { document.title = page && page.path !== "/" ? `${page.title} · ${site.name}` : site.name; }, [page, site.name]);
  const shown = site.pages.filter((p) => !p.hidden && (!p.isPrivate || user) && (!p.forAdmins || may?.admin) && !(p.guest && user));
  const groups = [...new Set(shown.map((p) => p.group))];
  const View = page?.view;
  let body: ReactNode;
  if (!page || !View) body = <Empty>There is no page here. <A to={site.pages[0].path}>Go to {site.pages[0].title}</A></Empty>;
  else if (page.isPrivate && user === undefined) body = <Empty>Loading…</Empty>;
  else if (page.isPrivate && !user) body = <div className="narrow"><p className="muted">Sign in to see this page.</p><AuthForm mode="login" /></div>;
  else if (page.forAdmins && !may) body = <Empty>Loading…</Empty>;
  else if (page.forAdmins && !may?.admin) body = <Empty>Only admins can see this page. <A to={site.pages[0].path}>Go to {site.pages[0].title}</A></Empty>;
  else body = <View key={path} />;
  const docs = site.layout === "docs";
  const at = shown.findIndex((p) => p.path === path);
  const outline = docs ? (site.index ?? []).filter((e) => e.path === path && e.id) : [];
  return (
    <Ctx.Provider value={{ site, path, go, user, setUser, may }}>
      <div className={site.layout === "top" ? "site" : `site side ${site.layout}`}>
        <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>Skip to content</a>
        <header className="menu">
          <A to={site.pages[0].path} className="brand">{site.logo && <img src={site.logo} alt="" />}{site.name}</A>
          {(docs || site.themes || site.source) && <div className="menu-tools">{docs && <Search index={site.index ?? []} />}{site.themes && <ThemeSwitch second={site.themes} icons={site.themeIcons ?? []} />}{site.source && <a className="search-open icon" href={site.source.to} target="_blank" rel="noreferrer" title={site.source.label} aria-label={site.source.label}>{site.source.icon}</a>}</div>}
          {(shown.length > 1 || site.auth) && <button className="btn quiet burger" aria-expanded={menu} onClick={() => setMenu(!menu)}>Menu</button>}
          <nav className={menu ? "open" : ""} aria-label="Pages">
            {shown.length > 1 && groups.map((g) => (
              <div className="group" key={g ?? ""}>
                {g && <span className="group-title">{g}</span>}
                {shown.filter((p) => p.group === g).map((p) => <A key={p.path} to={p.path} current={p.path === path}>{p.title}</A>)}
              </div>
            ))}
            {user && <SignOut quiet />}
          </nav>
        </header>
        <main id="main" tabIndex={-1}>
          {docs && page?.group && <p className="crumb">{page.group}</p>}
          {docs && outline.length > 1 && <details className="outline-small"><summary>On this page</summary><Outline entries={outline} /></details>}
          {body}
          {docs && at >= 0 && <nav className="turn" aria-label="Next and previous page">
            {at > 0 && <A to={shown[at - 1].path} className="card"><span className="muted">Previous</span>{shown[at - 1].title}</A>}
            {at < shown.length - 1 && <A to={shown[at + 1].path} className="card next"><span className="muted">Next</span>{shown[at + 1].title}</A>}
          </nav>}
        </main>
        {docs && <aside className="outline">{outline.length > 1 && <><p className="group-title">On this page</p><Outline entries={outline} spy key={path} /></>}</aside>}
      </div>
    </Ctx.Provider>
  );
}

// ---- docs layout ----
export function Outline({ entries, spy }: { entries: Entry[]; spy?: boolean }) {
  const [now, set] = useState(entries[0]?.id);
  const ids = entries.map((e) => e.id).join(" ");
  useEffect(() => {
    if (!spy) return;
    const f = () => {
      const all = ids.split(" ");
      const end = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
      set(end && window.scrollY > 0 ? all[all.length - 1] : all.filter((i) => (document.getElementById(i)?.getBoundingClientRect().top ?? 1e9) < 140).pop() ?? all[0]);
    };
    f();
    window.addEventListener("scroll", f, { passive: true });
    return () => window.removeEventListener("scroll", f);
  }, [ids, spy]);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const side = list.current?.closest(".outline"), item = list.current?.querySelector<HTMLElement>("[aria-current]");
    if (side && item) side.scrollTop = item.offsetTop - side.clientHeight / 2;
  }, [now]);
  return <ul ref={list}>{entries.map((e) => <li key={e.id}><A to={`${e.path}#${e.id}`} current={spy && e.id === now}>{e.title}</A></li>)}</ul>;
}

export function find(index: Entry[], text: string) {
  const terms = text.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return index.filter((e) => !e.id).slice(0, 8);
  const score = (e: Entry) => {
    const title = e.title.toLowerCase(), all = `${title} ${e.text.toLowerCase()}`;
    if (!terms.every((t) => all.includes(t))) return 0;
    return terms.reduce((n, t) => n + (title === t ? 100 : title.startsWith(t) ? 40 : title.includes(t) ? 20 : 1), 0);
  };
  return index.map((e) => ({ e, n: score(e) })).filter((x) => x.n > 0).sort((a, b) => b.n - a.n).slice(0, 12).map((x) => x.e);
}

export function Search({ index }: { index: Entry[] }) {
  const { go, site } = useApp();
  const box = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  const id = useId();
  const open = () => { setText(""); setAt(0); box.current?.showModal(); };
  useEffect(() => {
    const f = (e: globalThis.KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.matches("input, textarea, select");
      if ((e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) { e.preventDefault(); if (!box.current?.open) open(); }
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, []);
  const hits = useMemo(() => find(index, text), [index, text]);
  const pick = (e?: Entry) => { if (!e) return; box.current?.close(); go(e.path + (e.id ? `#${e.id}` : "")); };
  const near = (e: Entry) => {
    const term = text.toLowerCase().split(/\s+/).find((t) => t && e.text.toLowerCase().includes(t));
    const from = term ? Math.max(0, e.text.toLowerCase().indexOf(term) - 30) : 0;
    return (from ? "…" : "") + e.text.slice(from, from + 110);
  };
  return <>
    <button className="search-open" onClick={open} aria-keyshortcuts="/ Control+K"><span>Search</span><kbd>/</kbd></button>
    <dialog ref={box} className="search" aria-label="Search" onClick={(e) => { if (e.target === box.current) box.current.close(); }}>
      <div className="search-top"><input autoFocus className="input" type="text" placeholder="Search the docs" aria-label="Search the docs" role="combobox" aria-expanded aria-controls={id}
        aria-activedescendant={hits[at] ? `${id}${at}` : undefined} value={text} onChange={(e) => { setText(e.target.value); setAt(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setAt(Math.min(at + 1, hits.length - 1)); }
          if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(at - 1, 0)); }
          if (e.key === "Enter") { e.preventDefault(); pick(hits[at]); }
        }} /><button className="btn quiet" onClick={() => box.current?.close()}>Close</button></div>
      <ul id={id} role="listbox" aria-label="Results">{hits.map((e, i) => {
        const page = site.pages.find((p) => p.path === e.path);
        return <li key={e.path + e.id} id={`${id}${i}`} role="option" aria-selected={i === at} ref={i === at ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
          onClick={() => pick(e)} onMouseMove={() => setAt(i)}><strong>{e.title}</strong><span className="muted">{[page?.group, e.id && page?.title].filter(Boolean).join(" › ")}</span><span className="near">{near(e)}</span></li>;
      })}</ul>
      {!hits.length && <p className="empty" role="status">Nothing found for “{text}”.</p>}
    </dialog>
  </>;
}

export function ThemeSwitch({ second, icons }: { second: "dark" | "light"; icons: ReactNode[] }) {
  const root = document.documentElement;
  const isDark = () => (root.dataset.theme ?? (second === "light" || window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
  const [dark, set] = useState(() => {
    try { const t = window.localStorage.getItem("theme"); if (t && !root.dataset.theme) root.dataset.theme = t; } catch { /* storage can be off */ }
    return isDark();
  });
  const flip = () => {
    root.dataset.theme = isDark() ? "light" : "dark";
    set(isDark());
    try { window.localStorage.setItem("theme", root.dataset.theme); } catch { /* storage can be off */ }
  };
  return <button className="search-open icon" onClick={flip} title={dark ? "Use light colors" : "Use dark colors"} aria-label={dark ? "Use light colors" : "Use dark colors"}>{icons[dark ? 0 : 1]}</button>;
}

// ---- layout ----
export const cx = (...c: (string | false | undefined)[]) => c.filter(Boolean).join(" ");
export type Box = Look & { children?: ReactNode };
export function Anchor({ id }: { id?: string }) {
  const { path } = useApp();
  return id ? <A to={`${path}#${id}`} className="anchor"><span aria-hidden>#</span><span className="hide">Link to this section</span></A> : null;
}
export const Section = ({ title, id, look, line, children }: Box & { title?: string; id?: string }) => (
  <section className={cx("stack section", look)} id={id} data-vpp={line}>{title && <h2>{title}<Anchor id={id} /></h2>}{children}</section>
);
export const Card = ({ title, to, look, line, children }: Box & { title?: string; to?: string }) => (
  <div className={cx("stack card", to && "card-link", look)} data-vpp={line}>{title && <h3>{to ? <A to={to}>{title}</A> : title}</h3>}{children}</div>
);
export const RowBox = ({ look, line, children }: Box) => <div className={cx("row", look)} data-vpp={line}>{children}</div>;
export const Column = ({ look, line, children }: Box) => <div className={cx("stack", look)} data-vpp={line}>{children}</div>;
export const Grid = ({ columns, look, line, children }: Box & { columns: number }) => (
  <div className={cx("grid", look)} data-vpp={line} style={{ "--columns": columns } as React.CSSProperties}>{children}</div>
);
export const Hero = ({ title, text, picture, alt, look, line, children }: Box & { title: string; text?: string; picture?: string; alt?: string }) => (
  <div className={cx("hero stack", picture && "with-picture", look)} data-vpp={line}>
    <div className="stack"><h1>{title}</h1>{text && <p className="lead"><Rich text={text} /></p>}{children && <div className="row">{children}</div>}</div>
    {picture && <img src={picture} alt={alt} />}</div>
);
export const Details = ({ title, look, line, children }: Box & { title: string }) => (
  <details className={cx("details", look)} data-vpp={line}><summary>{title}</summary><div className="stack">{children}</div></details>
);
export function Tabs({ tabs, look, line }: Look & { tabs: { title: string; view: ReactNode }[] }) {
  const [at, set] = useState(0);
  const id = useId();
  const move = (n: number) => { const k = (n + tabs.length) % tabs.length; set(k); document.getElementById(`${id}${k}`)?.focus(); };
  return (
    <div className={cx("stack", look)} data-vpp={line}>
      <div className="tabs" role="tablist" onKeyDown={(e) => { if (e.key === "ArrowRight") move(at + 1); if (e.key === "ArrowLeft") move(at - 1); }}>
        {tabs.map((t, i) => <button key={i} id={`${id}${i}`} role="tab" aria-selected={i === at} tabIndex={i === at ? 0 : -1} onClick={() => set(i)}>{t.title}</button>)}
      </div>
      <div className="stack" role="tabpanel" aria-labelledby={`${id}${at}`} key={at}>{tabs[at].view}</div>
    </div>
  );
}
export function Show({ who, children }: { who: "signed-in" | "signed-out" | "admin"; children: ReactNode }) {
  const { user, may } = useApp();
  if (who === "admin") return may?.admin ? <>{children}</> : null;
  if (user === undefined) return null;
  return (who === "signed-in") === !!user ? <>{children}</> : null;
}

// ---- text ----
export function Rich({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/g);
  return <>{parts.map((p, i) => {
    if (/^\*\*.+\*\*$/.test(p)) return <strong key={i}>{p.slice(2, -2)}</strong>;
    if (/^`.+`$/.test(p)) return <code key={i}>{p.slice(1, -1)}</code>;
    const m = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(p);
    return m ? <A key={i} to={m[2]}>{m[1]}</A> : p;
  })}</>;
}
export const Heading = ({ text, small, id, look, line }: Look & { text: string; small?: boolean; id?: string }) =>
  small ? <h3 className={look} data-vpp={line}>{text}</h3> : <h2 className={look} id={id} data-vpp={line}>{text}<Anchor id={id} /></h2>;
export const Text = ({ text, look, line }: Look & { text: string }) => <p className={look} data-vpp={line}><Rich text={text} /></p>;
export const List = ({ items, steps, look, line }: Look & { items: string[]; steps?: boolean }) => {
  const li = items.map((t, i) => <li key={i}><Rich text={t} /></li>);
  return steps ? <ol className={look} data-vpp={line}>{li}</ol> : <ul className={look} data-vpp={line}>{li}</ul>;
};
// Highlighting: the first pattern that matches wins. c comment, s text, k keyword, f name, n number.
export const word = (s: string) => new RegExp(`\\b(?:${s.replaceAll(" ", "|")})\\b`, "y");
export const TEXT = /"(?:\\.|[^"\\\n])*"/y, NUMBER = /\b\d[\d_.]*\b/y;
export const LANGS: Record<string, [string, RegExp][]> = {
  vpp: [["c", /#.*/y], ["s", /"""[^]*?"""/y], ["s", TEXT], ["k", word("with data app include UI backend web-ui helm tui")], ["f", /[\w-]+(?=\()/y], ["f", /\.[\w-]+/y], ["n", /\b\d+(?:\.\d+)?(?:[a-z]+|%)?/y]],
  shell: [["c", /#.*/y], ["s", TEXT], ["k", /(?<=^|\n)\s*(?:\$ )?[\w./-]+/y], ["n", /(?<=\s)--?[\w-]+/y]],
  rust: [["c", /\/\/.*/y], ["s", TEXT], ["k", word("use pub fn let mut async await move match if else for in loop while return struct enum impl trait mod static const Ok Err Some None Self self true false")], ["f", /\b[a-z_]\w*!?(?=\()/y], ["n", NUMBER]],
  c: [["c", /\/\/.*|\/\*[^]*?\*\//y], ["s", TEXT], ["k", /#\s*\w+|\b(?:static|const|return|if|else|for|while|do|switch|case|break|continue|struct|void|int|bool|double|char|size_t|u?int\d+_t)\b/y], ["f", /\b[a-z_]\w*(?=\()/y], ["n", NUMBER]],
  lua: [["c", /--.*/y], ["s", TEXT], ["k", word("local function return if then else end for do require true false nil")], ["f", /\b[a-z_]\w*(?=\()/y], ["n", NUMBER]],
  tsx: [["c", /\/\/.*|\/\*[^]*?\*\//y], ["s", TEXT], ["k", word("import export default from const let function return if else type interface new null true false")], ["f", /<\/?[A-Z]\w*/y], ["f", /\b\w+(?=\()/y], ["n", NUMBER]],
  yaml: [["c", /#.*/y], ["s", TEXT], ["n", /\{\{[^]*?\}\}/y], ["k", /(?<=^|\n|- |\s)[\w./-]+(?=:(?:\s|$))/y]],
  json: [["k", /"(?:\\.|[^"\\])*"(?=\s*:)/y], ["s", TEXT], ["n", /\b(?:true|false|null)\b|-?\b\d[\d.]*/y]],
  sql: [["c", /--.*/y], ["s", /'[^']*'/y], ["k", word("CREATE TABLE INDEX IF NOT EXISTS SELECT FROM WHERE INSERT INTO VALUES UPDATE SET DELETE PRIMARY KEY REFERENCES DEFAULT NULL CHECK IN ON AND OR UNIQUE CASCADE GENERATED ALWAYS AS IDENTITY")], ["n", NUMBER]],
};
export function paint(code: string, lang?: string): ReactNode {
  const rules = lang ? LANGS[lang] : undefined;
  if (!rules) return code;
  const out: ReactNode[] = [];
  let plain = "";
  for (let i = 0; i < code.length;) {
    let hit: [string, string] | undefined;
    for (const [kind, re] of rules) {
      re.lastIndex = i;
      const m = re.exec(code);
      if (m && m[0]) { hit = [kind, m[0]]; break; }
    }
    // A plain word is taken whole, so a rule cannot match in the middle of it.
    const text = hit?.[1] ?? /[A-Za-z_]\w*|[^]/y.exec(code.slice(i))![0];
    if (hit) { out.push(plain, <span key={i} className={`t-${hit[0]}`}>{text}</span>); plain = ""; } else plain += text;
    i += text.length;
  }
  out.push(plain);
  return out;
}
export function Code({ code, title, lang, look, line }: Look & { code: string; title?: string; lang?: string }) {
  const [done, set] = useState(false);
  const copy = () => navigator.clipboard?.writeText(code).then(() => { set(true); window.setTimeout(() => set(false), 1500); }, () => {});
  return (
    <figure className={cx("code", look)} data-vpp={line}>
      <figcaption><span>{title || (lang && lang !== "text" ? { vpp: "V++", shell: "Shell", rust: "Rust", c: "C and C++", lua: "Lua", tsx: "TypeScript", yaml: "YAML", json: "JSON", sql: "SQL" }[lang] : "")}</span><button onClick={copy}>{done ? "Copied" : "Copy"}</button></figcaption>
      <pre tabIndex={0}><code>{useMemo(() => paint(code, lang), [code, lang])}</code></pre>
    </figure>
  );
}
export const Note = ({ text, kind, look, line }: Look & { text: string; kind: string }) => (
  <div className={cx("note", kind, look)} role="note" data-vpp={line}><Rich text={text} /></div>
);
export const Quote = ({ text, by, look, line }: Look & { text: string; by?: string }) => (
  <blockquote className={look} data-vpp={line}><Rich text={text} />{by && <footer>{by}</footer>}</blockquote>
);
export const Badge = ({ text, look, line }: Look & { text: string }) => <span className={cx("badge", look)} data-vpp={line}>{text}</span>;
export const Picture = ({ src, alt, width, look, line }: Look & { src: string; alt: string; width?: number }) => <img className={look} src={src} alt={alt} style={width ? { width } : undefined} loading="lazy" data-vpp={line} />;
export const Link = ({ text, to, look, line }: Look & { text: string; to: string }) => <span className={look} data-vpp={line}><A to={to}>{text}</A></span>;
export const StaticTable = ({ head, rows, look, line }: Look & { head: string[]; rows: string[][] }) => (
  <div className={cx("scroll", look)} tabIndex={0} data-vpp={line}><table><thead><tr>{head.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead>
    <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}><Rich text={c} /></td>)}</tr>)}</tbody></table></div>
);
export const Empty = ({ children }: { children: ReactNode }) => <p className="empty">{children}</p>;
export const Problem = ({ error }: { error?: string }) => (error ? <p className="problem" role="alert">{error}</p> : null);

// ---- actions ----
export function Button({ text, icon, to, calls, look, line }: Look & { text: string; icon?: ReactNode; to?: string; calls?: string }) {
  const [state, set] = useState<{ busy?: boolean; error?: string; done?: boolean }>({});
  if (to) return <span className={look} data-vpp={line}><A to={to} className={icon ? "btn icon" : "btn"} label={icon ? text : undefined}>{icon ?? text}</A></span>;
  const run = async () => {
    if (!calls) return;
    set({ busy: true });
    try { await api(calls, "POST"); set({ done: true }); changed(""); } catch (e) { set({ error: (e as Error).message }); }
  };
  return <span className={look} data-vpp={line}><button className={icon ? "btn icon" : "btn"} title={icon ? text : undefined} aria-label={icon ? text : undefined} disabled={state.busy} onClick={run}>{icon ?? text}</button>
    <span role="status" className="muted">{state.done ? " Done" : ""}</span><Problem error={state.error} /></span>;
}
export function SignInButton({ to, look, line }: Look & { to: string }) {
  const { user } = useApp();
  return user ? null : <Button text="Sign in" to={to} look={look} line={line} />;
}
export function SignOut({ quiet, look, line }: Look & { quiet?: boolean }) {
  const { user, setUser, go, site } = useApp();
  if (!user) return null;
  const out = () => api("/api/auth/logout", "POST").then(() => { setUser(null); go(site.pages.find((p) => !p.isPrivate)?.path ?? "/"); });
  return <span className={look} data-vpp={line}><button className={cx("btn", quiet && "quiet")} onClick={out}>Sign out</button></span>;
}

// ---- forms ----
export type Values = Record<string, string | boolean>;
export const start = (fields: Field[], row?: Row): Values => Object.fromEntries(fields.map((f) => {
  const v = row ? row[f.name] : f.initial;
  if (f.type === "bool") return [f.name, v === true];
  if (f.type === "list") return [f.name, JSON.stringify(v ?? [])];
  if (f.type === "time" && typeof v === "string") {
    const d = new Date(v);
    return [f.name, new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)];
  }
  return [f.name, v === undefined || v === null ? "" : String(v)];
}));
export const finish = (fields: Field[], v: Values) => Object.fromEntries(fields.map((f) => {
  const x = v[f.name];
  if (typeof x === "boolean") return [f.name, x];
  if (f.type === "list") return [f.name, JSON.parse(x || "[]")];
  if (x === "" && f.type !== "password") return [f.name, f.required && ["text", "long", "email", "url"].includes(f.type) ? "" : null];
  if (f.type === "ints" || f.type === "numbers") {
    const list = x.split(/[\s,;]+/).filter(Boolean).map(Number);
    if (!list.every(f.type === "ints" ? Number.isSafeInteger : Number.isFinite)) throw new Error(`${f.label}: write ${f.type === "ints" ? "whole numbers" : "numbers"} with commas between them`);
    return [f.name, list];
  }
  if (["int", "number", "link"].includes(f.type)) return [f.name, Number(x)];
  if (f.type === "time") return [f.name, new Date(x).toISOString()];
  return [f.name, x];
}));

export function Input({ field: f, value, set, signUp }: { field: Field; value: string | boolean; set: (v: string | boolean) => void; signUp?: boolean }) {
  const id = useId();
  const links = useApi<{ items: Row[] }>(f.link ? `${f.link.api}?size=100` : null, f.link?.api ?? "-");
  if (f.type === "bool") return <label className="check"><input type="checkbox" checked={value === true} onChange={(e) => set(e.target.checked)} /> {f.label}</label>;
  const v = String(value);
  const props = { id, className: "input", value: v, required: f.required, name: f.name,
    onChange: (e: { target: { value: string } }) => set(e.target.value) };
  if (f.type === "list") return <ListInput field={f} value={v} set={set} />;
  let el: ReactNode;
  if (f.type === "file" || f.type === "image") el = <Upload field={f} id={id} value={v} set={set} />;
  else if (f.type === "ints" || f.type === "numbers") el = <textarea {...props} rows={3} placeholder="1, 2, 3" />;
  else if (f.type === "long") el = <textarea {...props} rows={4} maxLength={20000} />;
  else if (f.options || f.link) {
    const opts = f.options ? f.options.map((o) => [o, words(o)]) : (links.data?.items ?? []).map((r) => [String(r.id), String(r[f.link!.label])]);
    el = <select {...props}><option value="" disabled={f.required}>{f.required ? "Choose…" : "None"}</option>{opts.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>;
  } else {
    const type = { int: "number", number: "number", date: "date", time: "datetime-local", email: "email", url: "url", password: "password" }[f.type] ?? "text";
    const auto = f.type === "email" ? "email" : f.type === "password" ? (signUp ? "new-password" : "current-password") : "off";
    el = <input {...props} type={type} step={f.type === "number" ? "any" : undefined} minLength={signUp && f.type === "password" ? 8 : undefined} autoComplete={auto} />;
  }
  return <div className="field"><label htmlFor={id}>{f.label}{!f.required && <span className="muted"> (optional)</span>}</label>{el}</div>;
}

/** Choices are check boxes. Anything else is typed one by one: Enter or a comma adds it. */
export function ListInput({ field: f, value, set }: { field: Field; value: string; set: (v: string) => void }) {
  const id = useId();
  const [now, type] = useState("");
  const [error, fail] = useState<string>();
  const have = JSON.parse(value || "[]") as (string | number)[];
  const save = (v: (string | number)[]) => { fail(undefined); set(JSON.stringify(v)); };
  if (f.choices) return <fieldset className="field picks"><legend>{f.label}</legend>
    {f.choices.map((c) => <label key={c} className="check"><input type="checkbox" checked={have.includes(c)}
      onChange={(e) => save(f.choices!.filter((x) => (x === c ? e.target.checked : have.includes(x))))} /> {words(c)}</label>)}</fieldset>;
  const number = f.item === "int" || f.item === "number";
  const add = (text: string) => {
    const t = text.trim();
    if (!t) { type(""); return; }
    const v = number ? Number(t) : t;
    const good = f.item === "int" ? Number.isSafeInteger(v) : f.item === "number" ? Number.isFinite(v) : f.item === "email" ? /^\S+@\S+\.\S+$/.test(t) : f.item === "url" ? /^https?:\/\//.test(t) : f.item === "date" ? /^\d{4}-\d\d-\d\d$/.test(t) : true;
    if (!good) { fail(({ int: "Use a whole number", number: "Use a number", email: "Use an email address", url: "Start with https:// or http://" } as Record<string, string>)[f.item!] ?? "Use a date"); return; }
    save([...have, v]); type("");
  };
  return <div className="field"><label htmlFor={id}>{f.label}<span className="muted"> (optional)</span></label>
    {have.length > 0 && <ul className="chips">{have.map((v, i) => <li key={i} className="badge">{f.item === "date" ? new Date(`${v}T00:00`).toLocaleDateString() : v}
      <button type="button" aria-label={`Remove ${v}`} onClick={() => save(have.filter((_, n) => n !== i))}>×</button></li>)}</ul>}
    <span className="row adder"><input id={id} className="input" name={f.name} value={now} type={f.item === "date" ? "date" : "text"} inputMode={number ? "decimal" : undefined} maxLength={f.item === "url" ? 2000 : 500} autoComplete="off"
      onChange={(e) => { const t = e.target.value; if (f.item !== "date" && t.endsWith(",")) add(t.slice(0, -1)); else type(t); }}
      onKeyDown={(e) => { if (e.key === "Enter" && now.trim()) { e.preventDefault(); add(now); } }}
      onBlur={() => add(now)} /><button type="button" className="btn quiet" onClick={() => add(now)}>Add</button></span>
    <Problem error={error} /></div>;
}

/** Sends a file as soon as it is chosen. The form then holds only its key and name. */
export function Upload({ field: f, id, value, set }: { field: Field; id: string; value: string; set: (v: string) => void }) {
  const [state, setState] = useState<{ busy?: boolean; error?: string }>({});
  const send = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) { setState({ error: "Files can be up to 10 MB" }); return; }
    setState({ busy: true });
    try {
      const res = await fetch(`/api/files?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
      const got = await res.json().catch(() => null);
      if (!res.ok || !got) throw new Error(got?.error ?? `The server answered ${res.status}`);
      set(got.file); setState({});
    } catch (e) { setState({ error: (e as Error).message }); }
  };
  return <div className="stack upload">
    {value && <p className="row"><FileLink value={value} image={f.type === "image"} label={f.label} /><button type="button" className="btn quiet" onClick={() => set("")}>Remove</button></p>}
    {!value && <input id={id} className="input" type="file" required={f.required} disabled={state.busy} accept={f.type === "image" ? "image/png,image/jpeg,image/gif,image/webp" : undefined}
      onChange={(e) => { void send(e.target.files?.[0]); }} />}
    {state.busy && <p className="muted" role="status">Uploading…</p>}
    <Problem error={state.error} />
  </div>;
}
export function FileLink({ value, image, label }: { value: string; image?: boolean; label: string }) {
  const name = value.slice(value.indexOf("/") + 1);
  const to = `/api/files/${value.split("/").map(encodeURIComponent).join("/")}`;
  return <a href={to} target="_blank" rel="noreferrer">{image ? <img className="thumb" src={to} alt={`${label}: ${name}`} loading="lazy" /> : name}</a>;
}

export function FormBox({ fields, row, submit, action, cancel, signUp, look, line, keep }: Look & {
  fields: Field[]; row?: Row; submit: (v: Record<string, unknown>) => Promise<string | void>; action: string; cancel?: () => void; signUp?: boolean; keep?: boolean;
}) {
  const [values, set] = useState(() => start(fields, row));
  const [state, setState] = useState<{ busy?: boolean; error?: string; done?: string }>({});
  const send = async (e: FormEvent) => {
    e.preventDefault();
    setState({ busy: true });
    try {
      const done = await submit(finish(fields, values));
      if (!keep) set(start(fields));
      setState({ done: done ?? undefined });
    } catch (err) { setState({ error: (err as Error).message }); }
  };
  return (
    <form className={cx("stack form", look)} onSubmit={send} data-vpp={line}>
      {fields.map((f) => <Input key={f.name} field={f} value={values[f.name]} signUp={signUp} set={(v) => set((o) => ({ ...o, [f.name]: v }))} />)}
      <Problem error={state.error} />
      <div className="row"><button className="btn" disabled={state.busy}>{action}</button>
        {cancel && <button type="button" className="btn quiet" onClick={cancel}>Cancel</button>}
        <span role="status" className="muted">{state.done}</span></div>
    </form>
  );
}
export function AuthForm({ mode, extra = [], after, other, look, line }: Look & { mode: "login" | "register"; extra?: Field[]; after?: string; other?: string }) {
  const { site, user, setUser, go, path } = useApp();
  if (user) return <p className={look} data-vpp={line}>You are signed in as {user.email}.</p>;
  const fields: Field[] = mode === "login" || !extra.length ? [
    { name: "email", label: "Email", type: "email", required: true }, { name: "password", label: "Password", type: "password", required: true }] : extra;
  return <div className={cx("stack", look)} data-vpp={line}>
    <FormBox keep fields={fields} signUp={mode === "register"} action={mode === "login" ? "Sign in" : "Create account"} submit={async (v) => {
      const got = await api<User & { sent?: string }>(`/api/auth/${mode}`, "POST", v);
      if (got.sent) return got.sent;
      setUser(got); changed(""); if (after && after !== path) go(after);
    }} />
    {site.signIn?.({ mode })}
    {other && <p className="muted">{mode === "login" ? <>No account yet? <A to={other}>Create one</A></> : <>Have an account? <A to={other}>Sign in</A></>}</p>}
  </div>;
}
export function DataForm({ model, look, line }: Look & { model: Model }) {
  const { may } = useApp();
  const some = model.guard?.kind === "follows" && !!may?.rows[model.guard.api!]?.length;
  if (!some && !allowed(may, model, "create")) return null;
  return <FormBox fields={model.fields} action={`Add ${model.name.toLowerCase()}`} look={look} line={line}
    submit={async (v) => { await api(model.api, "POST", v); changed(model.api); return "Added"; }} />;
}
export function RouteForm({ path, method, fields, returns, look, line }: Look & { path: string; method: string; fields: Field[]; returns: string[] }) {
  const [answer, set] = useState<Record<string, unknown>>();
  return <div className={cx("stack", look)} data-vpp={line}>
    <FormBox keep fields={fields} action="Send" submit={async (v) => {
      set(undefined);
      const query = new URLSearchParams(Object.entries(v).filter(([, x]) => x !== null).map(([k, x]) => [k, String(x)]));
      set(method === "GET" ? await api(`${path}?${query}`) : await api(path, method, v)); if (method !== "GET") changed("");
    }} />
    {answer && <dl role="status">{returns.map((k) => <div key={k}><dt>{words(k)}</dt><dd>{Array.isArray(answer[k]) ? answer[k].join(", ") || "–" : String(answer[k])}</dd></div>)}</dl>}
  </div>;
}

// ---- rows ----
export const words = (s: string) => { const t = s.replace(/[_-]/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
export const query = (o: Record<string, unknown>) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v !== undefined).map(([k, v]) => [k, String(v)])).toString();

export function Cell({ field: f, row, links, toggle }: { field: Field; row: Row; links: Record<string, Row[] | undefined>; toggle?: () => void }) {
  const v = row[f.name];
  if (f.type === "bool") return <input type="checkbox" checked={v === true} disabled={!toggle} onChange={toggle} aria-label={f.label} />;
  if (v === null || v === undefined || v === "") return <span className="muted">–</span>;
  if (f.type === "list") return (v as unknown[]).length ? <span className="chips">{(v as (string | number)[]).map((x, i) => <span key={i} className="badge">
    {f.item === "date" ? new Date(`${x}T00:00`).toLocaleDateString() : f.item === "url" ? <a href={String(x)} target="_blank" rel="noreferrer">{x}</a> : f.choices ? words(String(x)) : x}</span>)}</span> : <span className="muted">–</span>;
  if (f.options) return <span className="badge">{words(String(v))}</span>;
  if (f.link) return <>{String(links[f.link.api]?.find((r) => r.id === v)?.[f.link.label] ?? `#${v}`)}</>;
  if (f.type === "date") return <>{new Date(`${v}T00:00`).toLocaleDateString()}</>;
  if (f.type === "time") return <>{new Date(String(v)).toLocaleString()}</>;
  if (f.type === "file" || f.type === "image") return <FileLink value={String(v)} image={f.type === "image"} label={f.label} />;
  if (f.type === "url") return <a href={String(v)} target="_blank" rel="noreferrer">{String(v)}</a>;
  return <>{String(v)}</>;
}
export function useLinks(model: Model) {
  const apis = [...new Set(model.fields.flatMap((f) => (f.link ? [f.link.api] : [])))].join(" ");
  const [links, set] = useState<Record<string, Row[]>>({});
  useEffect(() => {
    if (!apis) return;
    const load = (a: string) => api<{ items: Row[] }>(`${a}?size=100`).then((d) => set((o) => ({ ...o, [a]: d.items })), () => {});
    const all = apis.split(" ");
    all.forEach(load);
    const f = (e: Event) => { const a = (e as CustomEvent).detail; if (all.includes(a)) load(a); };
    window.addEventListener("vpp:changed", f);
    return () => window.removeEventListener("vpp:changed", f);
  }, [apis]);
  return links;
}
// ---- wishes: what .does() adds to a part of a page ----
export type Change = { hide?: boolean; className?: string; badge?: string; text?: Record<string, string> };
export type ExtraProps = { children: ReactNode; rows: Row[]; user: ({ id: number; email: string } & Record<string, unknown>) | null };
export type Wish = { css?: string; change?: (row: Row, now: Date) => Change; default?: (p: ExtraProps) => ReactNode };
export const WishCtx = createContext<{ change?: Wish["change"]; tell: (rows: Row[]) => void } | null>(null);
export function Extra({ by, name, rows: data, children }: { by: Wish; name: string; rows?: boolean; children: ReactNode }) {
  const { user } = useApp();
  const [rows, setRows] = useState<Row[]>([]);
  const value = useMemo(() => (data ? { change: by.change, tell: setRows } : null), [by, data]);
  const Around = by.default;
  const part = <WishCtx.Provider value={value}>{children}</WishCtx.Provider>;
  return <div className={`extra ${name}`}>{by.css && <style>{`.${name} {${by.css}}`}</style>}{Around ? <Around rows={rows} user={user ?? null}>{part}</Around> : part}</div>;
}
/** The rows to show, and what the wish changes in each. Only a wish on the part itself counts, not one on the page around it. */
export function useWish(rows: Row[] | undefined) {
  const wish = useContext(WishCtx);
  const now = new Date();
  const change = (r: Row): Change => { try { return wish?.change?.(r, now) ?? {}; } catch { return {}; } };
  const shown = wish?.change ? rows?.filter((r) => !change(r).hide) : rows;
  const tell = wish?.tell;
  useEffect(() => { if (tell && shown) tell(shown); }, [tell, rows]);
  useEffect(() => (tell ? () => tell([]) : undefined), [tell]);
  return { change, shown };
}
export const Mark = ({ text }: { text?: string }) => (text ? <> <span className="badge">{text}</span></> : null);

export interface RowsProps extends Look {
  model: Model; columns?: string[]; canEdit?: boolean; canDelete?: boolean; search?: boolean; filter?: Record<string, unknown>; live?: boolean; cards?: boolean;
}
export function Rows({ model, columns, canEdit, canDelete, search, filter = {}, live, cards, look, line }: RowsProps) {
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<number>();
  const [error, setError] = useState<string>();
  const { may } = useApp();
  const links = useLinks(model);
  const { data, error: failed } = useApi<{ items: Row[]; total: number; size: number }>(`${model.api}?${query({ ...filter, q, page })}`, model.api, live);
  const { change, shown } = useWish(data?.items);
  const fields = columns ? columns.map((c) => model.fields.find((f) => f.name === c)!) : model.fields;
  const act = async (go: () => Promise<unknown>) => { setError(undefined); try { await go(); changed(model.api); } catch (e) { setError((e as Error).message); } };
  const body = (r: Row) => Object.fromEntries(model.fields.map((f) => [f.name, r[f.name]]));
  const remove = (r: Row) => act(() => api(`${model.api}/${r.id}`, "DELETE"));
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  useEffect(() => { if (page > pages) setPage(pages); }, [page, pages]);
  const edits = (r: Row) => !!canEdit && allowed(may, model, "update", r), deletes = (r: Row) => !!canDelete && allowed(may, model, "delete", r);
  const any = !!shown?.some((r) => edits(r) || deletes(r));
  const tools = (r: Row) => (
    <span className="tools">
      {edits(r) && <button className="btn quiet" onClick={() => setOpen(r.id)} aria-label={`Edit ${r[model.title]}`}>Edit</button>}
      {deletes(r) && <DeleteButton name={String(r[model.title])} go={() => remove(r)} />}
    </span>
  );
  const cell = (f: Field, r: Row) => change(r).text?.[f.name] ?? <Cell field={f} row={r} links={links} toggle={edits(r) ? () => act(() => api(`${model.api}/${r.id}`, "PUT", { ...body(r), [f.name]: !r[f.name] })) : undefined} />;
  const editor = (r: Row) => <FormBox fields={model.fields} row={r} action="Save" keep cancel={() => setOpen(undefined)}
    submit={async (v) => { await api(`${model.api}/${r.id}`, "PUT", v); setOpen(undefined); changed(model.api); }} />;
  return (
    <div className={cx("stack", look)} data-vpp={line}>
      {search && <input className="input" type="search" placeholder="Search" aria-label="Search" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />}
      <Problem error={error ?? failed?.message} />
      {!data && !failed && <Empty>Loading…</Empty>}
      {shown && !shown.length && <Empty>{q ? "Nothing matches." : "Nothing here yet."}</Empty>}
      {shown && shown.length > 0 && (cards ? (
        <div className="grid" style={{ "--columns": 3 } as React.CSSProperties}>{shown.map((r) => (
          <div className={cx("card stack", change(r).className)} key={r.id}>{open === r.id ? editor(r) : <>
            <h3>{change(r).text?.[model.title] ?? String(r[model.title])}<Mark text={change(r).badge} /></h3>
            <dl>{fields.filter((f) => f.name !== model.title).map((f) => <div key={f.name} data-field={f.name}><dt>{f.label}</dt><dd>{cell(f, r)}</dd></div>)}</dl>
            {(edits(r) || deletes(r)) && tools(r)}</>}
          </div>))}
        </div>
      ) : (
        <div className="scroll"><table>
          <thead><tr>{fields.map((f) => <th key={f.name} scope="col" data-field={f.name}>{f.label}</th>)}{any && <th scope="col"><span className="hide">Actions</span></th>}</tr></thead>
          <tbody>{shown.map((r) => open === r.id
            ? <tr key={r.id}><td colSpan={fields.length + 1}>{editor(r)}</td></tr>
            : <tr key={r.id} className={change(r).className}>{fields.map((f, i) => <td key={f.name} data-field={f.name}>{cell(f, r)}{i === Math.max(0, fields.findIndex((x) => x.name === model.title)) && <Mark text={change(r).badge} />}</td>)}{any && <td>{tools(r)}</td>}</tr>)}</tbody>
        </table></div>
      ))}
      {pages > 1 && <div className="row pager"><button className="btn quiet" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
        <span className="muted">Page {page} of {pages}</span><button className="btn quiet" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button></div>}
    </div>
  );
}
export function DeleteButton({ name, go }: { name: string; go: () => void }) {
  const [sure, set] = useState(false);
  useEffect(() => { if (!sure) return; const t = window.setTimeout(() => set(false), 4000); return () => window.clearTimeout(t); }, [sure]);
  return <button className="btn quiet danger" onClick={() => (sure ? go() : set(true))} aria-label={sure ? `Really delete ${name}` : `Delete ${name}`}>{sure ? "Really?" : "Delete"}</button>;
}
export function Board({ model, by, filter = {}, live, look, line }: Look & { model: Model; by: string; filter?: Record<string, unknown>; live?: boolean }) {
  const field = model.fields.find((f) => f.name === by)!;
  const { data, error: failed } = useApi<{ items: Row[]; total: number }>(`${model.api}?${query({ ...filter, size: 100 })}`, model.api, live);
  const { change, shown } = useWish(data?.items);
  const [error, setError] = useState<string>();
  const move = async (r: Row, to: string) => {
    setError(undefined);
    try { await api(`${model.api}/${r.id}`, "PUT", { ...Object.fromEntries(model.fields.map((f) => [f.name, r[f.name]])), [by]: to }); changed(model.api); }
    catch (e) { setError((e as Error).message); }
  };
  return (
    <div className={cx("stack", look)} data-vpp={line}>
      <Problem error={error ?? failed?.message} />
      {data && data.total > data.items.length && <p className="muted">Showing {data.items.length} of {data.total}.</p>}
      <div className="grid board" style={{ "--columns": field.options!.length } as React.CSSProperties}>
        {field.options!.map((o) => {
          const rows = shown?.filter((r) => r[by] === o) ?? [];
          return <div className="lane stack" key={o} onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { const r = data?.items.find((x) => String(x.id) === e.dataTransfer.getData("text/plain")); if (r && r[by] !== o) move(r, o); }}>
            <h3>{words(o)} <span className="muted">{rows.length}</span></h3>
            {rows.map((r) => <div className={cx("card", change(r).className)} key={r.id} draggable onDragStart={(e) => e.dataTransfer.setData("text/plain", String(r.id))}>
              <p>{String(r[model.title])}<Mark text={change(r).badge} /></p>
              <select className="input" aria-label={`Move ${r[model.title]}`} value={o} onChange={(e) => move(r, e.target.value)}>{field.options!.map((x) => <option key={x} value={x}>{words(x)}</option>)}</select>
            </div>)}
          </div>;
        })}
      </div>
    </div>
  );
}
export function Stat({ label, model, filter = {}, route, value, live, look, line }: Look & { label: string; model?: Model; filter?: Record<string, unknown>; route?: string; value?: string; live?: boolean }) {
  const { data, error } = useApi<Record<string, unknown>>(route ?? `${model!.api}?${query({ ...filter, size: 1 })}`, model?.api ?? "", live);
  return <div className={cx("stat", look)} data-vpp={line}><span className="number">{error ? "–" : data ? String(data[value ?? "total"]) : "…"}</span><span className="muted">{error ? error.message : label}</span></div>;
}
export function Progress({ label, model, filter = {}, live, look, line }: Look & { label: string; model: Model; filter?: Record<string, unknown>; live?: boolean }) {
  const all = useApi<{ total: number }>(`${model.api}?size=1`, model.api, live).data?.total;
  const part = useApi<{ total: number }>(`${model.api}?size=1&${query(filter)}`, model.api, live).data?.total;
  const known = all !== undefined && part !== undefined;
  return <div className={cx("progress stack", look)} data-vpp={line}>
    <p>{label} <span className="muted">{known ? `${part} of ${all}` : "…"}</span></p>
    <progress max={Math.max(all ?? 1, 1)} value={part ?? 0} aria-label={label} />
  </div>;
}
export const dayOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export function Calendar({ model, by, filter = {}, live, look, line }: Look & { model: Model; by: string; filter?: Record<string, unknown>; live?: boolean }) {
  const [month, set] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const next = new Date(month.getFullYear(), month.getMonth() + 1, 1);
  const timed = model.fields.find((f) => f.name === by)?.type === "time";
  const edge = (d: Date) => (timed ? d.toISOString() : dayOf(d));
  const { data, error } = useApi<{ items: Row[]; total: number }>(`${model.api}?size=100&${query({ ...filter, [`${by}_from`]: edge(month), [`${by}_to`]: edge(next) })}`, model.api, live);
  const days: Record<string, Row[]> = {};
  const { change, shown } = useWish(data?.items);
  for (const r of [...(shown ?? [])].sort((a, b) => String(a[by]).localeCompare(String(b[by])) || a.id - b.id)) (days[timed ? dayOf(new Date(String(r[by]))) : String(r[by])] ??= []).push(r);
  const first = (month.getDay() + 7 - weekStart()) % 7;
  const names = Array.from({ length: 7 }, (_, i) => new Date(2023, 0, 1 + i + weekStart()).toLocaleDateString(undefined, { weekday: "short" }));
  const count = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate(), today = dayOf(new Date());
  const go = (n: number) => set(new Date(month.getFullYear(), month.getMonth() + n, 1));
  return <div className={cx("stack", look)} data-vpp={line}>
    <div className="row month-bar">
      <strong aria-live="polite">{month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</strong>
      <button type="button" className="btn quiet" aria-label="Month before" onClick={() => go(-1)}>‹</button>
      <button type="button" className="btn quiet" aria-label="Month after" onClick={() => go(1)}>›</button>
    </div>
    <Problem error={error?.message} />
    <div className="month">
      {names.map((n) => <span key={n} className="muted week" aria-hidden="true">{n}</span>)}
      {Array.from({ length: count }, (_, i) => {
        const d = new Date(month.getFullYear(), month.getMonth(), i + 1), key = dayOf(d), here = days[key] ?? [];
        return <div key={key} className={cx("day", key === today && "today", !here.length && "free")} style={i ? undefined : { gridColumnStart: first + 1 }}>
          <time dateTime={key}><span className="weekday">{names[(first + i) % 7]} </span>{i + 1}</time>
          {here.map((r) => <span key={r.id} className={cx("event", change(r).className)}>{timed && <span className="muted">{new Date(String(r[by])).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} </span>}{change(r).text?.[model.title] ?? String(r[model.title])}<Mark text={change(r).badge} /></span>)}
        </div>;
      })}
    </div>
    {data && data.total > data.items.length && <p className="muted">Showing 100 of {data.total} in this month.</p>}
  </div>;
}
/** 0 is Sunday. Browsers that do not know how the visitor's country does it start on Monday. */
export function weekStart() {
  try {
    const l = new Intl.Locale(navigator.language) as Intl.Locale & { getWeekInfo?: () => { firstDay: number }; weekInfo?: { firstDay: number } };
    return ((l.getWeekInfo?.() ?? l.weekInfo)?.firstDay ?? 1) % 7;
  } catch { return 1; }
}
export function Chart({ model, by, live, look, line }: Look & { model: Model; by: string; live?: boolean }) {
  const field = model.fields.find((f) => f.name === by)!;
  const { data, error } = useApi<{ value: string | null; count: number }[]>(`${model.api}/by/${by}`, model.api, live);
  const keys = field.options ?? ["true", "false"];
  const n = (k: string) => data?.find((d) => d.value === k)?.count ?? 0;
  const top = Math.max(1, ...keys.map(n));
  return <figure className={cx("chart stack", look)} data-vpp={line}><figcaption>{words(model.api.slice(5))} by {field.label.toLowerCase()}</figcaption><Problem error={error?.message} />
    {keys.map((k) => <div className="bar" key={k}><span>{field.options ? words(k) : k === "true" ? "Yes" : "No"}</span><span className="track"><span style={{ width: `${(n(k) / top) * 100}%` }} /></span><span>{n(k)}</span></div>)}</figure>;
}

// ---- leaderboards ----
export const initials = (s: string) => s.trim().split(/\s+/).slice(0, 2).map((w) => [...w][0]?.toUpperCase() ?? "").join("");
export const hue = (s: string) => [...s].reduce((n, c) => (n * 31 + c.codePointAt(0)!) % 360, 7);
export const Face = ({ name }: { name: string }) => <span className="face" style={{ "--hue": hue(name) } as React.CSSProperties} aria-hidden="true">{initials(name)}</span>;
export const place = (n: number) => `${n}${n % 100 > 10 && n % 100 < 14 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th"}`;

export function Ranking({ model, groups, by, of, live, look, line }: Look & { model: Model; groups: Model; by: string; of: string; live?: boolean }) {
  const read = () => Number(new URLSearchParams(window.location.search).get("open")) || 0;
  const [open, setOpen] = useState(read);
  useEffect(() => {
    const f = () => setOpen(read());
    window.addEventListener("popstate", f);
    return () => window.removeEventListener("popstate", f);
  }, []);
  const show = (id: number) => { window.history.pushState(null, "", window.location.pathname + (id ? `?open=${id}` : "")); setOpen(id); };
  const links = useLinks(groups);
  const { data, error } = useApi<{ items: Row[]; total: number }>(`${groups.api}?size=100`, groups.api, live);
  const link = groups.fields.find((f) => f.link);
  const about = (g: Row) => (link ? String(links[link.link!.api]?.find((r) => r.id === g[link.name])?.[link.link!.label] ?? "") : "");
  const group = data?.items.find((g) => g.id === open);
  return (
    <div className={cx("stack", look)} data-vpp={line}>
      <Problem error={error?.message} />
      {!data && !error && <Empty>Loading…</Empty>}
      {data && open > 0 && <button className="btn quiet back" onClick={() => show(0)}>← All</button>}
      {data && open > 0 && !group && <Empty>That one is not here any more.</Empty>}
      {data && !open && !data.items.length && <Empty>Nothing here yet.</Empty>}
      {data && !open && data.items.length > 0 && <div className="grid" style={{ "--columns": 3 } as React.CSSProperties}>{data.items.map((g) => (
        <button className="card pick" key={g.id} onClick={() => show(g.id)}><strong>{String(g[groups.title])}</strong><span className="muted">{about(g)}</span></button>))}</div>}
      {data && !open && data.total > data.items.length && <p className="muted">Showing {data.items.length} of {data.total}.</p>}
      {group && <Standings key={group.id} {...{ model, groups, by, of, live, group }} about={about(group)} />}
    </div>
  );
}
export function Standings({ model, groups, by, of, live, group, about }: { model: Model; groups: Model; by: string; of: string; live?: boolean; group: Row; about: string }) {
  const { may } = useApp();
  const { data, error: failed } = useApi<{ items: Row[]; total: number }>(`${model.api}?${query({ [of]: group.id, size: 100 })}`, model.api, live);
  const [error, setError] = useState<string>();
  const [edit, setEdit] = useState<number>();
  const mine = allowed(may, model, "update", { id: 0, [of]: group.id });
  const points = (r: Row) => Number(r[by] ?? 0);
  const { change, shown } = useWish(data?.items);
  const rows = [...(shown ?? [])].sort((a, b) => points(b) - points(a) || a.id - b.id);
  const all = rows.reduce((n, r) => n + Math.max(0, points(r)), 0);
  const rank = (r: Row) => 1 + rows.filter((x) => points(x) > points(r)).length; // equal points share a place
  const act = async (go: () => Promise<unknown>) => { setError(undefined); try { await go(); changed(model.api); } catch (e) { setError((e as Error).message); } };
  const add = (r: Row, n: number) => act(() => api(`${model.api}/${r.id}/${by}`, "POST", { add: n }));
  const label = model.fields.find((f) => f.name === by)!.label.toLowerCase();
  const others = model.fields.filter((f) => f.name !== of);
  const top = rows.filter((r) => points(r) > 0 && rank(r) <= 3).slice(0, 3);
  return (
    <div className="stack">
      <div><h2>{String(group[groups.title])}</h2>{about && <p className="muted">{about}</p>}</div>
      <Problem error={error ?? failed?.message} />
      {!data && !failed && <Empty>Loading…</Empty>}
      {data && !rows.length && <Empty>Nobody is on this board yet.</Empty>}
      {top.length > 0 && <div className="podium">{top.map((r) => (
        <div className="card" key={r.id} data-place={rank(r)}><span className="muted">{place(rank(r))}</span><span className="who"><Face name={String(r[model.title])} />{String(r[model.title])}</span>
          <span><span className="number">{points(r)}</span> <span className="muted">{label}</span></span></div>))}</div>}
      {rows.length > 0 && <ol className="card standings">{rows.map((r) => edit === r.id
        ? <li key={r.id} className="open"><FormBox fields={others} row={r} action="Save" keep cancel={() => setEdit(undefined)} submit={async (v) => {
            await api(`${model.api}/${r.id}`, "PUT", { ...v, [of]: group.id }); setEdit(undefined); changed(model.api); }} /></li>
        : <li key={r.id} className={change(r).className}>
            <span className="place">{rank(r)}</span><Face name={String(r[model.title])} />
            <span className="who"><strong>{String(r[model.title])}<Mark text={change(r).badge} /></strong>{all > 0 && <span className="muted">{Math.round((Math.max(0, points(r)) / all) * 100)}% of {label}</span>}</span>
            {mine ? <span className="stepper" role="group" aria-label={`${r[model.title]}'s ${label}`}>
              <button onClick={() => add(r, -1)} disabled={points(r) <= 0} aria-label={`One less for ${r[model.title]}`}>−</button>
              <output>{points(r)}</output>
              <button onClick={() => add(r, 1)} aria-label={`One more for ${r[model.title]}`}>+</button></span> : <span className="score">{points(r)}</span>}
            {mine && <span className="tools"><button className="btn quiet" onClick={() => setEdit(r.id)} aria-label={`Edit ${r[model.title]}`}>Edit</button>
              <DeleteButton name={String(r[model.title])} go={() => act(() => api(`${model.api}/${r.id}`, "DELETE"))} /></span>}
          </li>)}</ol>}
      {data && data.total > rows.length && <p className="muted">Showing {rows.length} of {data.total}.</p>}
      {mine && data && <details className="card"><summary>Add to this board</summary><FormBox fields={others} action="Add" submit={async (v) => {
        await api(model.api, "POST", { ...v, [of]: group.id }); changed(model.api); return "Added"; }} /></details>}
      {may?.admin && groups.guard?.kind === "admins" && <details className="card"><summary>Who can change this board</summary><RowAdmins model={groups} id={group.id} /></details>}
    </div>
  );
}

// ---- admins ----
export type Person = { id: number; name: string; email: string; is_admin: boolean };
export function RowAdmins({ model, id }: { model: Model; id: number }) {
  const path = `${model.api}/${id}/admins`;
  const people = useApi<Person[]>("/api/auth/people", "/api/auth/people"), own = useApi<number[]>(path, path);
  const [error, setError] = useState<string>();
  const [now, setNow] = useState<Record<number, boolean>>({}); // shown at once, and taken back when the server says no
  const flip = async (p: Person, on: boolean) => {
    setError(undefined); setNow((o) => ({ ...o, [p.id]: on }));
    try { await api(`${path}/${p.id}`, on ? "PUT" : "DELETE"); } catch (e) { setNow((o) => ({ ...o, [p.id]: !on })); setError((e as Error).message); }
  };
  return <div className="stack people"><Problem error={error ?? people.error?.message ?? own.error?.message} />
    {people.data?.map((p) => <label className="check" key={p.id}><input type="checkbox" checked={p.is_admin || (now[p.id] ?? !!own.data?.includes(p.id))} disabled={p.is_admin || !own.data} onChange={(e) => flip(p, e.target.checked)} />
      <span>{p.name} <span className="muted">{p.is_admin ? "admin of everything" : p.name !== p.email && p.email}</span></span></label>)}
    <p className="muted">People need an account before you can pick them.</p></div>;
}
export function People({ look, line }: Look) {
  const { may, user } = useApp();
  const { data, error: failed } = useApi<Person[]>(may?.admin ? "/api/auth/people" : null, "/api/auth/people");
  const [error, setError] = useState<string>();
  if (!may?.admin) return null;
  const flip = async (p: Person) => { setError(undefined); try { await api(`/api/auth/people/${p.id}`, "PUT", { admin: !p.is_admin }); changed("/api/auth/people"); } catch (e) { setError((e as Error).message); } };
  return <div className={cx("stack people", look)} data-vpp={line}><Problem error={error ?? failed?.message} />
    {data?.map((p) => <div className="person" key={p.id}><Face name={p.name || p.email} /><span className="who"><strong>{p.name}</strong>{p.name !== p.email && <span className="muted">{p.email}</span>}</span>
      {p.id === user?.id ? <span className="badge">Admin, you</span> : <button className="btn quiet" onClick={() => flip(p)} aria-label={`${p.is_admin ? "Remove admin from" : "Make admin:"} ${p.name}`}>{p.is_admin ? "Remove admin" : "Make admin"}</button>}</div>)}</div>;
}
export const Holder = ({ look, line, children }: Box) => <div className={cx("widget", look)} data-vpp={line}>{children}</div>;
