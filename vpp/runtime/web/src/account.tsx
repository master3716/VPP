// Pages for links in emails, and other ways to sign in. Fixed code that ships with the V++ compiler.
import { useEffect, useState } from "react";

import { A, api, AuthForm, changed, FormBox, Problem, useApp, type User } from "./lib";

const mail = @@MAIL@@, google = @@GOOGLE@@;

/** The part after # is not a place on the page here. It is a secret, so it leaves the address bar at once. */
function useSecret() {
  const [secret] = useState(() => decodeURIComponent(window.location.hash.slice(1)));
  useEffect(() => { window.history.replaceState(null, "", window.location.pathname); }, []);
  return secret;
}

function Forgot() {
  const [open, set] = useState(false);
  if (!open) return <p><button type="button" className="btn quiet" onClick={() => set(true)}>Forgot your password?</button></p>;
  return <FormBox keep fields={[{ name: "email", label: "Your email", type: "email", required: true }]} action="Send me a link" cancel={() => set(false)}
    submit={async (v) => { await api("/api/auth/forgot", "POST", v); return "If there is an account for that email, a link is on its way."; }} />;
}

export function signIn({ mode }: { mode: "login" | "register" }) {
  return <>
    {google && <p><a className="btn quiet" href="/api/auth/google">Continue with Google</a></p>}
    {mail && mode === "login" && <Forgot />}
  </>;
}

export function ResetPassword() {
  const { site, setUser, go } = useApp();
  const token = useSecret();
  if (!token) return <div className="narrow stack"><h1>Choose a new password</h1><p>Open the link in your email again, or ask for a new one.</p><AuthForm mode="login" /></div>;
  return <div className="narrow stack">
    <h1>Choose a new password</h1>
    <FormBox signUp keep fields={[{ name: "password", label: "New password", type: "password", required: true }]} action="Save and sign in"
      submit={async (v) => { setUser(await api<User>("/api/auth/reset", "POST", { token, password: v.password })); changed(""); go(site.pages[0].path); }} />
  </div>;
}

export function ConfirmEmail() {
  const { site, setUser, go } = useApp();
  const token = useSecret();
  const [error, fail] = useState<string>();
  // A button, because some mail programs open every link before the person does.
  return <div className="narrow stack">
    <h1>Confirm your email</h1>
    <p><button type="button" className="btn" disabled={!token} onClick={() => {
      api<User>("/api/auth/confirm", "POST", { token }).then((u) => { setUser(u); changed(""); go(site.pages[0].path); }, (e: Error) => fail(e.message));
    }}>This is my email</button></p>
    <Problem error={error ?? (token ? undefined : "Open the link in your email again.")} />
  </div>;
}

export function GoogleProblem() {
  const { site } = useApp();
  const said = useSecret();
  return <div className="narrow stack"><h1>Google sign-in did not work</h1><p>{said || "Try again."}</p><p><A to={site.pages[0].path}>Go back</A></p></div>;
}
