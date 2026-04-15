import styles from "./FilterBar.module.css";

type Level = "all" | "red" | "yellow" | "green";

interface Props {
  active: Level;
  onFilter: (level: Level) => void;
  date: string;
  onDateChange: (date: string) => void;
}

const LEVELS: Level[] = ["all", "red", "yellow", "green"];

export default function FilterBar({ active, onFilter, date, onDateChange }: Props) {
  return (
    <div className={styles.bar}>
      {LEVELS.map((l) => (
        <button
          key={l}
          className={`${styles.btn} ${active === l ? styles.active : ""}`}
          onClick={() => onFilter(l)}
        >
          {l === "all" ? "All" : l.charAt(0).toUpperCase() + l.slice(1)}
        </button>
      ))}
      <input
        type="date"
        className={styles.dateInput}
        value={date}
        onChange={(e) => onDateChange(e.target.value)}
        aria-label="Analysis date"
      />
    </div>
  );
}
