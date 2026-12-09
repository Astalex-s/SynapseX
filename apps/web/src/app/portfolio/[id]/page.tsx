"use client";

import { use, useEffect, useState } from "react";
import type { components } from "@synapsex/api-client";
import { json, WorkspaceApiError } from "../../../shared/workspace-api";

export default function CasePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <PublicCase key={id} id={id} />;
}

function PublicCase({ id }: { id: string }) {
  const [item, setItem] = useState<components["schemas"]["PublishedCase"]>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const request = new AbortController();
    void json<components["schemas"]["PublishedCase"]>(`/api/v1/portfolio/${encodeURIComponent(id)}`,
      { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setItem(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(failure instanceof WorkspaceApiError && failure.status === 404
        ? "Кейс недоступен." : "Не удалось загрузить кейс.");
    });
    return () => request.abort();
  }, [id, retry]);
  return <main style={{ maxWidth: "68ch", margin: "48px auto", padding: "0 20px", overflowWrap: "anywhere" }}>
    {item && <article><h1>{item.title}</h1><p style={{ whiteSpace: "pre-wrap" }}>{item.body}</p></article>}
    {!item && !error && <p role="status">Загружаем кейс…</p>}
    {error && <><p role="alert">{error}</p><button onClick={() => {
      setError("");
      setRetry((value) => value + 1);
    }}>Повторить</button></>}
  </main>;
}
