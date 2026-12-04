import Link from "next/link";

export default function Home() {
  return (
    <main>
      <h1>SynapseX</h1>
      <Link href="/login">Войти в рабочее пространство</Link>
    </main>
  );
}
