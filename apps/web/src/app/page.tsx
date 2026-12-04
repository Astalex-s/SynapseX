import Image from "next/image";
import Link from "next/link";
import { BrandMark } from "./brand-mark";
import styles from "./landing.module.css";

const features = [
  { title: "Входящие", text: "Записывайте идеи и сохраняйте ссылки, пока они под рукой." },
  { title: "Задачи", text: "Превращайте входящие в задачи. Добавляйте сроки, приоритеты и теги, сохраняя исходную запись." },
  { title: "Сегодня", text: "Смотрите задачи на день и просроченные дела. Переносите сроки и отмечайте выполненное здесь же." },
];

export default function Home() {
  return (
    <div className={styles.page}>
      <main className={styles.main}>
        <div className={styles.firstScreen}>
          <header className={styles.header}>
            <Link href="/" className={styles.brand} aria-label="SynapseX"><span aria-hidden="true">Synapse</span><BrandMark size={30} /></Link>
            <nav className={styles.nav} aria-label="Навигация по сайту">
              <a href="#features">Возможности</a>
              <Link className={styles.entry} href="/login">Войти <span aria-hidden="true">↗</span></Link>
            </nav>
          </header>
          <section className={styles.hero}>
            <div className={styles.copy}>
              <h1>Планируйте день.<br />Доводите дела до конца.</h1>
              <p>Веб-планировщик для задач, идей и ссылок. Собирайте всё во «Входящих» и выбирайте, что сделать сегодня.</p>
              <Link className={styles.primary} href="/login">Открыть SynapseX <span aria-hidden="true">↗</span></Link>
            </div>
            <Image className={styles.heroImage} src="/planning-hero.webp" alt="" width={1280} height={853} preload unoptimized />
          </section>
        </div>
        <section className={styles.features} id="features" aria-labelledby="features-heading">
          <h2 id="features-heading">От идеи до выполненной задачи</h2>
          <div className={styles.cards}>
            {features.map(({ title, text }) => <article key={title}><h3>{title}</h3><p>{text}</p></article>)}
          </div>
        </section>
      </main>
      <footer className={styles.footer}><span>SynapseX</span><Link href="/login">Войти в рабочее пространство</Link></footer>
    </div>
  );
}
