import type { ReactNode } from "react";
import styles from "./DashboardLayout.module.css";

interface Props {
  children: ReactNode;
  page: "portfolio" | "alerts";
  onNavigate: (page: "portfolio" | "alerts") => void;
}

export default function DashboardLayout({ children, page, onNavigate }: Props) {
  return (
    <div className={styles.layout}>
      <nav className={styles.sidebar}>
        <h1 className={styles.logo}>Stock Master</h1>
        <ul className={styles.nav}>
          <li className={page === "portfolio" ? styles.active : ""} onClick={() => onNavigate("portfolio")}>
            Portfolio
          </li>
          <li className={page === "alerts" ? styles.active : ""} onClick={() => onNavigate("alerts")}>
            Alerts
          </li>
        </ul>
      </nav>
      <main className={styles.main}>{children}</main>
    </div>
  );
}
