import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

const container = document.getElementById("root");

if (!container) {
  throw new Error("Корневой элемент приложения отсутствует");
}

createRoot(container).render(
  <StrictMode>
    <main className="grid min-h-screen place-items-center bg-zinc-950 px-6 text-zinc-50">
      <h1 className="text-4xl font-semibold tracking-tight">SynapseX</h1>
    </main>
  </StrictMode>,
);
