"use client";

import type { ButtonHTMLAttributes } from "react";
import styles from "./icon-action.module.css";

const icons = {
  edit: <path d="m14 5 5 5M4 20l5-1L20 8l-4-4L5 15z" />,
  complete: <path d="m5 12 4 4L19 6" />,
  reopen: <path d="M5 10a8 8 0 1 1 1 7M5 5v5h5" />,
  date: <path d="M4 6h16v14H4zM4 10h16M8 3v5m8-5v5m-8 6h3" />,
  add: <path d="M12 5v14M5 12h14" />,
  child: <path d="M5 4v11h10m-4-4 4 4-4 4m7-13h4m-2-2v4" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  archive: <path d="M4 9h16v11H4zM3 4h18v5H3zM9 13h6" />,
  restore: <path d="M4 9h16v11H4zM3 4h18v5H3zM12 17v-6m-3 3 3-3 3 3" />,
  inspect: <path d="M5 4h14v16H5zM9 8h6m-6 4h6m-6 4h4" />,
  previous: <path d="m15 6-6 6 6 6" />,
  next: <path d="m9 6 6 6-6 6" />,
  bell: <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0" />,
  timer: <path d="M9 3h6m-3 8v4l2 2M20 14a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z" />,
} as const;

export function IconAction({ icon, label, ...button }: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon: keyof typeof icons; label: string;
}) {
  return <span className={styles.action}>
    <button {...button} type="button" className={styles.button} aria-label={label}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {icons[icon]}
      </svg>
    </button>
    <span className={styles.tooltip} aria-hidden="true">{label}</span>
  </span>;
}
