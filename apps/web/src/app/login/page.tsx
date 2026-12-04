"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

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
      setSession(null);
      setWorkspaces([]);
      setSelected(null);
    });
  }

  return (
    <main>
      <h1>{session ? "Рабочие пространства" : "Вход в SynapseX"}</h1>
      {pending && <p role="status">Загрузка…</p>}
      {error && <p role="alert">{error}</p>}
      {session ? (
        <section>
          <p>{session.email}</p>
          <button type="button" disabled={pending} onClick={logout}>Выйти</button>
          {workspaces.length === 0 && !pending && !error && <p>Доступных пространств пока нет.</p>}
          <ul>
            {workspaces.map(({ id, name }) => (
              <li key={id}>
                <button type="button" disabled={pending} onClick={() => openWorkspace(id)}>
                  {name}
                </button>
              </li>
            ))}
          </ul>
          {hasMore && (
            <button type="button" disabled={pending} onClick={() => withPending(async () => {
              const next = await loadWorkspaces(workspaces.at(-1)?.id);
              setWorkspaces([...workspaces, ...next]);
              setHasMore(next.length === 100);
            })}>Показать ещё</button>
          )}
          {selected && (
            <section>
              <h2>{selected.name}</h2>
              <Link href={`/workspace/${selected.id}`}>Открыть рабочее пространство</Link>
            </section>
          )}
        </section>
      ) : (
        <form onSubmit={login}>
          <p><label>Почта <input required name="email" type="email" autoComplete="username" maxLength={254} /></label></p>
          <p><label>Пароль <input required name="password" type="password" autoComplete="current-password" maxLength={1024} /></label></p>
          <button type="submit" disabled={pending}>Войти</button>
        </form>
      )}
    </main>
  );
}
