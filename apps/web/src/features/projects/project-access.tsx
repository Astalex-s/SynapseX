"use client";

import { useState, type FormEvent } from "react";
import { workspaceErrorMessage, write } from "../../shared/workspace-api";
import common from "../../shared/record-list.module.css";

export function ProjectAccess({ url }: { url: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [grant, setGrant] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await write<null>(url, { email: email.trim(), password, grant }, "PUT");
      setMessage(grant ? "Доступ на просмотр выдан." : "Доступ отозван.");
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      // Require a fresh password for every access change, including retries.
      setPassword("");
      setBusy(false);
    }
  }

  return <details>
    <summary>Управление доступом</summary>
    <form className={common.editor} onSubmit={submit}>
      <label>Email участника рабочего пространства <input type="email" required maxLength={254}
        value={email} readOnly={busy} onChange={(event) => setEmail(event.target.value)} /></label>
      <label>Действие <select value={grant ? "grant" : "revoke"} disabled={busy}
        onChange={(event) => setGrant(event.target.value === "grant")}>
        <option value="grant">Разрешить просмотр</option>
        <option value="revoke">Отозвать доступ</option>
      </select></label>
      <label>Ваш текущий пароль <input type="password" autoComplete="current-password" required
        maxLength={1024} value={password} readOnly={busy} onChange={(event) => setPassword(event.target.value)} /></label>
      <div className={common.actions}><button disabled={busy}>Подтвердить</button></div>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  </details>;
}
