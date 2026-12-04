"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { BrandMark } from "../brand-mark";
import styles from "./login.module.css";

type Session = { email: string; csrf_token: string };
type Workspace = { id: string; name: string; role: string };

async function loadWorkspaces(after?: string): Promise<Workspace[]> {
  const query = after ? `?after=${encodeURIComponent(after)}` : "";
  const response = await fetch(`/api/v1/workspaces${query}`, { cache: "no-store" });
  if (!response.ok) throw new Error("Не удалось загрузить рабочие пространства.");
  return response.json();
}

async function loadIdentity(): Promise<{ session: Session | null; spaces: Workspace[] }> {
  const response = await fetch("/api/v1/session", { cache: "no-store" });
  if (response.status === 401) return { session: null, spaces: [] };
  if (!response.ok) throw new Error("Не удалось проверить вход.");
  return { session: await response.json(), spaces: await loadWorkspaces() };
}

export default function Login() {
  const [session, setSession] = useState<Session | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selected, setSelected] = useState<Workspace | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [pending, setPending] = useState(true);
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    let active = true;
    void loadIdentity()
      .then(({ session, spaces }) => {
        if (!active) return;
        setSession(session);
        setWorkspaces(spaces);
        setHasMore(spaces.length === 100);
      })
      .catch(() => {
        if (active) setError("Не удалось проверить вход. Обновите страницу для повтора.");
      })
      .finally(() => {
        if (active) setPending(false);
      });
    return () => { active = false; };
  }, []);

  async function withPending(action: () => Promise<void>) {
    setPending(true);
    setError("");
    try {
      await action();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Запрос не выполнен.");
    } finally {
      setPending(false);
    }
  }

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    await withPending(async () => {
      const response = await fetch("/api/v1/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      if (response.status === 401) throw new Error("Проверьте почту и пароль.");
      if (response.status === 429) throw new Error("Слишком много попыток. Попробуйте позже.");
      if (!response.ok) throw new Error("Вход сейчас недоступен.");
      const { session, spaces } = await loadIdentity();
      setSession(session);
      setWorkspaces(spaces);
      setHasMore(spaces.length === 100);
    });
  }

  async function openWorkspace(id: string) {
    await withPending(async () => {
      const response = await fetch(`/api/v1/workspaces/${id}`, { cache: "no-store" });
      if (response.status === 404) throw new Error("Рабочее пространство недоступно.");
      if (!response.ok) throw new Error("Не удалось открыть рабочее пространство.");
      setSelected(await response.json());
    });
  }

  async function logout() {
    if (!session) return;
    await withPending(async () => {
      const response = await fetch("/api/v1/session", {
        method: "DELETE",
        headers: { "X-CSRF-Token": session.csrf_token },
      });
      if (!response.ok && response.status !== 401) throw new Error("Не удалось завершить сеанс.");
      setShowPassword(false);
      setSession(null);
      setWorkspaces([]);
      setSelected(null);
    });
  }

  return (
    <main className={styles.page}>
      <div className={styles.frame}>
        <div className={styles.brandPanel} aria-hidden="true">
          <div className={styles.mark}><BrandMark size={260} /></div>
          <span className={styles.wordmark}>SynapseX</span>
        </div>
        <section className={styles.content} aria-labelledby="login-title">
          <div className={styles.contentInner}>
            <h1 id="login-title">{session ? "Рабочие пространства" : "Вход в SynapseX"}</h1>
            {pending && <p className={styles.status} role="status">Загрузка…</p>}
            {error && <p className={styles.error} role="alert">{error}</p>}
            {session ? (
              <section>
                <div className={styles.account}>
                  <p>{session.email}</p>
                  <button type="button" className={styles.secondary} disabled={pending} onClick={logout}>Выйти</button>
                </div>
                {workspaces.length === 0 && !pending && !error && <p>Доступных пространств пока нет.</p>}
                <ul className={styles.workspaces}>
                  {workspaces.map(({ id, name }) => (
                    <li key={id}>
                      <button type="button" className={styles.workspaceButton} disabled={pending} onClick={() => openWorkspace(id)}>
                        {name}
                        <span aria-hidden="true">↗</span>
                      </button>
                    </li>
                  ))}
                </ul>
                {hasMore && (
                  <button type="button" className={styles.secondary} disabled={pending} onClick={() => withPending(async () => {
                    const next = await loadWorkspaces(workspaces.at(-1)?.id);
                    setWorkspaces([...workspaces, ...next]);
                    setHasMore(next.length === 100);
                  })}>Показать ещё</button>
                )}
                {selected && (
                  <section className={styles.workspaceDetails}>
                    <h2>{selected.name}</h2>
                    <Link className={styles.primary} href={`/workspace/${selected.id}`}>Открыть рабочее пространство</Link>
                  </section>
                )}
              </section>
            ) : (
              <form className={styles.form} aria-busy={pending} onSubmit={login}>
                <label htmlFor="login-email">Почта</label>
                <input id="login-email" required name="email" type="email" autoComplete="username" maxLength={254} />
                <label htmlFor="login-password">Пароль</label>
                <div className={styles.password}>
                  <input id="login-password" required name="password" type={showPassword ? "text" : "password"}
                    autoComplete="current-password" maxLength={1024} />
                  <button type="button" className={styles.passwordToggle} aria-controls="login-password"
                    onClick={() => setShowPassword((visible) => !visible)}>
                    {showPassword ? "Скрыть" : "Показать"}
                  </button>
                </div>
                <button className={styles.primary} type="submit" disabled={pending}>Войти</button>
              </form>
            )}
          </div>
        </section>
      </div>
    </main>
  );
}
