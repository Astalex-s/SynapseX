import { WorkspaceShell } from "./workspace-shell";

export default async function WorkspacePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <WorkspaceShell key={id} id={id} />;
}
