"use client";

import { useState } from "react";
import common from "../../shared/record-list.module.css";
import { Articles } from "./articles";
import { WorkspaceFiles } from "./files";
import { WorkspaceNotes } from "./notes";
import { KnowledgeSearch } from "./search";

const sections = { notes: "Заметки", articles: "Карточки", search: "Поиск по материалам", files: "Файлы" } as const;

export function Knowledge(props: { workspaceId: string; canEdit: boolean }) {
  const [section, setSection] = useState<keyof typeof sections>("notes");
  return <>
    <div className={common.actions} role="group" aria-label="Материалы">
      {(["notes", "articles", "search", "files"] as const).map((key) => <button key={key} type="button"
        aria-pressed={section === key} onClick={() => setSection(key)}>{sections[key]}</button>)}
    </div>
    {section === "notes" && <WorkspaceNotes {...props} />}
    {section === "articles" && <Articles {...props} />}
    {section === "search" && <KnowledgeSearch {...props} />}
    {section === "files" && <WorkspaceFiles {...props} />}
  </>;
}
