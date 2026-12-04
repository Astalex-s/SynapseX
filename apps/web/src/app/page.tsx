import Link from "next/link";
import { BrandMark } from "./brand-mark";

export default function Home() {
  return (
    <main>
      <div className="brand-intro">
        <BrandMark size={96} />
        <h1>SynapseX</h1>
        <Link href="/login">Войти в рабочее пространство</Link>
      </div>
    </main>
  );
}
