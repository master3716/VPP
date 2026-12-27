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
  initial?: string | number | boolean;
  link?: { api: string; label: string };
}
export interface Model {
  name: string;
  api: string;
  title: string;
  searchable: boolean;
  fields: Field[];
}
export interface PageInfo {
  path: string;
  title: string;
  group?: string;
  hidden?: boolean;
  isPrivate?: boolean;
  guest?: boolean;
  view: () => ReactNode;
}
export interface Entry { path: string; id: string; title: string; text: string }
type Look = { look?: string; line?: string };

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
const changed = (path: string) => window.dispatchEvent(new CustomEvent("vpp:changed", { detail: path }));

function useApi<T>(path: string | null, watch: string, live = false) {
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
interface Site {
  name: string; pages: PageInfo[]; hash: boolean; auth: boolean; layout: "top" | "side" | "docs"; index?: Entry[]; themes?: "dark" | "light"; themeIcons?: ReactNode[]; source?: { to: string; label: string; icon: ReactNode }; logo?: string;
}
type User = { id: number; email: string } | null | undefined;
const Ctx = createContext<{ site: Site; path: string; go: (to: string) => void; user: User; setUser: (u: User) => void } | null>(null);
const useApp = () => useContext(Ctx)!;
// Static sites keep the page in the part after #, as plain words, so any host can serve them.
const toHash = (to: string) => {
  const [path, part] = to.split("#");
  return "#" + path.slice(1).replaceAll("/", "--") + (part ? "---" + part : "");
};
const fromHash = (hash: string) => {
  const [path, part] = hash.replace(/^#\/?/, "").split(/---(.*)/s);
  return "/" + path.replaceAll("--", "/") + (part ? "#" + part : "");
};
const isOutside = (to: string) => /^[a-z]+:/i.test(to);

function A({ to, children, className, current, label }: { to: string; children: ReactNode; className?: string; current?: boolean; label?: string }) {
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
  const shown = site.pages.filter((p) => !p.hidden && (!p.isPrivate || user) && !(p.guest && user));
  const groups = [...new Set(shown.map((p) => p.group))];
  const View = page?.view;
  let body: ReactNode;
  if (!page || !View) body = <Empty>There is no page here. <A to={site.pages[0].path}>Go to {site.pages[0].title}</A></Empty>;
  else if (page.isPrivate && user === undefined) body = <Empty>Loading…</Empty>;
  else if (page.isPrivate && !user) body = <div className="narrow"><p className="muted">Sign in to see this page.</p><AuthForm mode="login" /></div>;
  else body = <View key={path} />;
  const docs = site.layout === "docs";
  const at = shown.findIndex((p) => p.path === path);
  const outline = docs ? (site.index ?? []).filter((e) => e.path === path && e.id) : [];
  return (
    <Ctx.Provider value={{ site, path, go, user, setUser }}>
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
function Outline({ entries, spy }: { entries: Entry[]; spy?: boolean }) {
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

function find(index: Entry[], text: string) {
  const terms = text.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return index.filter((e) => !e.id).slice(0, 8);
  const score = (e: Entry) => {
    const title = e.title.toLowerCase(), all = `${title} ${e.text.toLowerCase()}`;
    if (!terms.every((t) => all.includes(t))) return 0;
    return terms.reduce((n, t) => n + (title === t ? 100 : title.startsWith(t) ? 40 : title.includes(t) ? 20 : 1), 0);
  };
  return index.map((e) => ({ e, n: score(e) })).filter((x) => x.n > 0).sort((a, b) => b.n - a.n).slice(0, 12).map((x) => x.e);
}

function Search({ index }: { index: Entry[] }) {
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

function ThemeSwitch({ second, icons }: { second: "dark" | "light"; icons: ReactNode[] }) {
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
const cx = (...c: (string | false | undefined)[]) => c.filter(Boolean).join(" ");
type Box = Look & { children?: ReactNode };
function Anchor({ id }: { id?: string }) {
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
export function Show({ who, children }: { who: "signed-in" | "signed-out"; children: ReactNode }) {
  const { user } = useApp();
  if (user === undefined) return null;
  return (who === "signed-in") === !!user ? <>{children}</> : null;
}

// ---- text ----
function Rich({ text }: { text: string }) {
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
const word = (s: string) => new RegExp(`\\b(?:${s.replaceAll(" ", "|")})\\b`, "y");
const TEXT = /"(?:\\.|[^"\\\n])*"/y, NUMBER = /\b\d[\d_.]*\b/y;
const LANGS: Record<string, [string, RegExp][]> = {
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
function paint(code: string, lang?: string): ReactNode {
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
const Empty = ({ children }: { children: ReactNode }) => <p className="empty">{children}</p>;
const Problem = ({ error }: { error?: string }) => (error ? <p className="problem" role="alert">{error}</p> : null);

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
type Values = Record<string, string | boolean>;
const start = (fields: Field[], row?: Row): Values => Object.fromEntries(fields.map((f) => {
  const v = row ? row[f.name] : f.initial;
  if (f.type === "bool") return [f.name, v === true];
  if (f.type === "time" && typeof v === "string") {
    const d = new Date(v);
    return [f.name, new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)];
  }
  return [f.name, v === undefined || v === null ? "" : String(v)];
}));
const finish = (fields: Field[], v: Values) => Object.fromEntries(fields.map((f) => {
  const x = v[f.name];
  if (typeof x === "boolean") return [f.name, x];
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

function Input({ field: f, value, set, signUp }: { field: Field; value: string | boolean; set: (v: string | boolean) => void; signUp?: boolean }) {
  const id = useId();
  const links = useApi<{ items: Row[] }>(f.link ? `${f.link.api}?size=100` : null, f.link?.api ?? "-");
  if (f.type === "bool") return <label className="check"><input type="checkbox" checked={value === true} onChange={(e) => set(e.target.checked)} /> {f.label}</label>;
  const v = String(value);
  const props = { id, className: "input", value: v, required: f.required, name: f.name,
    onChange: (e: { target: { value: string } }) => set(e.target.value) };
  let el: ReactNode;
  if (f.type === "ints" || f.type === "numbers") el = <textarea {...props} rows={3} placeholder="1, 2, 3" />;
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

function FormBox({ fields, row, submit, action, cancel, signUp, look, line, keep }: Look & {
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
  const { user, setUser, go, path } = useApp();
  if (user) return <p className={look} data-vpp={line}>You are signed in as {user.email}.</p>;
  const fields: Field[] = mode === "login" || !extra.length ? [
    { name: "email", label: "Email", type: "email", required: true }, { name: "password", label: "Password", type: "password", required: true }] : extra;
  return <div className={cx("stack", look)} data-vpp={line}>
    <FormBox keep fields={fields} signUp={mode === "register"} action={mode === "login" ? "Sign in" : "Create account"} submit={async (v) => {
      setUser(await api<User>(`/api/auth/${mode}`, "POST", v)); changed(""); if (after && after !== path) go(after);
    }} />
    {other && <p className="muted">{mode === "login" ? <>No account yet? <A to={other}>Create one</A></> : <>Have an account? <A to={other}>Sign in</A></>}</p>}
  </div>;
}
export const DataForm = ({ model, look, line }: Look & { model: Model }) => (
  <FormBox fields={model.fields} action={`Add ${model.name.toLowerCase()}`} look={look} line={line}
    submit={async (v) => { await api(model.api, "POST", v); changed(model.api); return "Added"; }} />
);
export function RouteForm({ path, method, fields, returns, look, line }: Look & { path: string; method: string; fields: Field[]; returns: string[] }) {
  const [answer, set] = useState<Record<string, unknown>>();
  return <div className={cx("stack", look)} data-vpp={line}>
    <FormBox keep fields={fields} action="Send" submit={async (v) => {
      set(undefined);
      const query = new URLSearchParams(Object.entries(v).filter(([, x]) => x !== null).map(([k, x]) => [k, String(x)]));
      set(method === "GET" ? await api(`${path}?${query}`) : await api(path, method, v)); if (method !== "GET") changed("");
    }} />
    {answer && <dl role="status">{returns.map((k) => <div key={k}><dt>{words(k)}</dt><dd>{String(answer[k])}</dd></div>)}</dl>}
  </div>;
}

// ---- rows ----
const words = (s: string) => { const t = s.replace(/[_-]/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
const query = (o: Record<string, unknown>) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v !== undefined).map(([k, v]) => [k, String(v)])).toString();

function Cell({ field: f, row, links, toggle }: { field: Field; row: Row; links: Record<string, Row[] | undefined>; toggle?: () => void }) {
  const v = row[f.name];
  if (f.type === "bool") return <input type="checkbox" checked={v === true} disabled={!toggle} onChange={toggle} aria-label={f.label} />;
  if (v === null || v === undefined || v === "") return <span className="muted">–</span>;
  if (f.options) return <span className="badge">{words(String(v))}</span>;
  if (f.link) return <>{String(links[f.link.api]?.find((r) => r.id === v)?.[f.link.label] ?? `#${v}`)}</>;
  if (f.type === "date") return <>{new Date(`${v}T00:00`).toLocaleDateString()}</>;
  if (f.type === "time") return <>{new Date(String(v)).toLocaleString()}</>;
  if (f.type === "url") return <a href={String(v)} target="_blank" rel="noreferrer">{String(v)}</a>;
  return <>{String(v)}</>;
}
function useLinks(model: Model) {
  const apis = [...new Set(model.fields.flatMap((f) => (f.link ? [f.link.api] : [])))].join(" ");
  const [links, set] = useState<Record<string, Row[]>>({});
  useEffect(() => {
    if (!apis) return;
    for (const a of apis.split(" ")) api<{ items: Row[] }>(`${a}?size=100`).then((d) => set((o) => ({ ...o, [a]: d.items })), () => {});
  }, [apis]);
  return links;
}
interface RowsProps extends Look {
  model: Model; columns?: string[]; canEdit?: boolean; canDelete?: boolean; search?: boolean; filter?: Record<string, unknown>; live?: boolean; cards?: boolean;
}
export function Rows({ model, columns, canEdit, canDelete, search, filter = {}, live, cards, look, line }: RowsProps) {
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<number>();
  const [error, setError] = useState<string>();
  const links = useLinks(model);
  const { data, error: failed } = useApi<{ items: Row[]; total: number; size: number }>(`${model.api}?${query({ ...filter, q, page })}`, model.api, live);
  const fields = columns ? columns.map((c) => model.fields.find((f) => f.name === c)!) : model.fields;
  const act = async (go: () => Promise<unknown>) => { setError(undefined); try { await go(); changed(model.api); } catch (e) { setError((e as Error).message); } };
  const body = (r: Row) => Object.fromEntries(model.fields.map((f) => [f.name, r[f.name]]));
  const remove = (r: Row) => act(() => api(`${model.api}/${r.id}`, "DELETE"));
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  useEffect(() => { if (page > pages) setPage(pages); }, [page, pages]);
  const tools = (r: Row) => (
    <span className="tools">
      {canEdit && <button className="btn quiet" onClick={() => setOpen(r.id)} aria-label={`Edit ${r[model.title]}`}>Edit</button>}
      {canDelete && <DeleteButton name={String(r[model.title])} go={() => remove(r)} />}
    </span>
  );
  const cell = (f: Field, r: Row) => <Cell field={f} row={r} links={links} toggle={canEdit ? () => act(() => api(`${model.api}/${r.id}`, "PUT", { ...body(r), [f.name]: !r[f.name] })) : undefined} />;
  const editor = (r: Row) => <FormBox fields={model.fields} row={r} action="Save" keep cancel={() => setOpen(undefined)}
    submit={async (v) => { await api(`${model.api}/${r.id}`, "PUT", v); setOpen(undefined); changed(model.api); }} />;
  return (
    <div className={cx("stack", look)} data-vpp={line}>
      {search && <input className="input" type="search" placeholder="Search" aria-label="Search" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />}
      <Problem error={error ?? failed?.message} />
      {!data && !failed && <Empty>Loading…</Empty>}
      {data && !data.items.length && <Empty>{q ? "Nothing matches." : "Nothing here yet."}</Empty>}
      {data && data.items.length > 0 && (cards ? (
        <div className="grid" style={{ "--columns": 3 } as React.CSSProperties}>{data.items.map((r) => (
          <div className="card stack" key={r.id}>{open === r.id ? editor(r) : <>
            <h3>{String(r[model.title])}</h3>
            <dl>{fields.filter((f) => f.name !== model.title).map((f) => <div key={f.name}><dt>{f.label}</dt><dd>{cell(f, r)}</dd></div>)}</dl>
            {(canEdit || canDelete) && tools(r)}</>}
          </div>))}
        </div>
      ) : (
        <div className="scroll"><table>
          <thead><tr>{fields.map((f) => <th key={f.name} scope="col">{f.label}</th>)}{(canEdit || canDelete) && <th scope="col"><span className="hide">Actions</span></th>}</tr></thead>
          <tbody>{data.items.map((r) => open === r.id
            ? <tr key={r.id}><td colSpan={fields.length + 1}>{editor(r)}</td></tr>
            : <tr key={r.id}>{fields.map((f) => <td key={f.name}>{cell(f, r)}</td>)}{(canEdit || canDelete) && <td>{tools(r)}</td>}</tr>)}</tbody>
        </table></div>
      ))}
      {pages > 1 && <div className="row pager"><button className="btn quiet" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
        <span className="muted">Page {page} of {pages}</span><button className="btn quiet" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button></div>}
    </div>
  );
}
function DeleteButton({ name, go }: { name: string; go: () => void }) {
  const [sure, set] = useState(false);
  useEffect(() => { if (!sure) return; const t = window.setTimeout(() => set(false), 4000); return () => window.clearTimeout(t); }, [sure]);
  return <button className="btn quiet danger" onClick={() => (sure ? go() : set(true))} aria-label={sure ? `Really delete ${name}` : `Delete ${name}`}>{sure ? "Really?" : "Delete"}</button>;
}
export function Board({ model, by, filter = {}, live, look, line }: Look & { model: Model; by: string; filter?: Record<string, unknown>; live?: boolean }) {
  const field = model.fields.find((f) => f.name === by)!;
  const { data, error: failed } = useApi<{ items: Row[]; total: number }>(`${model.api}?${query({ ...filter, size: 100 })}`, model.api, live);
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
          const rows = data?.items.filter((r) => r[by] === o) ?? [];
          return <div className="lane stack" key={o} onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { const r = data?.items.find((x) => String(x.id) === e.dataTransfer.getData("text/plain")); if (r && r[by] !== o) move(r, o); }}>
            <h3>{words(o)} <span className="muted">{rows.length}</span></h3>
            {rows.map((r) => <div className="card" key={r.id} draggable onDragStart={(e) => e.dataTransfer.setData("text/plain", String(r.id))}>
              <p>{String(r[model.title])}</p>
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
export function Chart({ model, by, live, look, line }: Look & { model: Model; by: string; live?: boolean }) {
  const field = model.fields.find((f) => f.name === by)!;
  const { data, error } = useApi<{ value: string | null; count: number }[]>(`${model.api}/by/${by}`, model.api, live);
  const keys = field.options ?? ["true", "false"];
  const n = (k: string) => data?.find((d) => d.value === k)?.count ?? 0;
  const top = Math.max(1, ...keys.map(n));
  return <figure className={cx("chart stack", look)} data-vpp={line}><figcaption>{words(model.api.slice(5))} by {field.label.toLowerCase()}</figcaption><Problem error={error?.message} />
    {keys.map((k) => <div className="bar" key={k}><span>{field.options ? words(k) : k === "true" ? "Yes" : "No"}</span><span className="track"><span style={{ width: `${(n(k) / top) * 100}%` }} /></span><span>{n(k)}</span></div>)}</figure>;
}
export const Holder = ({ look, line, children }: Box) => <div className={cx("widget", look)} data-vpp={line}>{children}</div>;
