import { useState, useRef, useEffect } from "react";
import { NSE_SYMBOLS } from "../data/nseSymbols";
import styles from "./StockSearch.module.css";

interface Props {
  onAdd: (symbol: string) => void;
  existing: string[];
}

export default function StockSearch({ onAdd, existing }: Props) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const filtered = query.length >= 1
    ? NSE_SYMBOLS.filter(
        (s) =>
          !existing.includes(s.symbol) &&
          (s.symbol.toLowerCase().includes(query.toLowerCase()) ||
            s.name.toLowerCase().includes(query.toLowerCase()))
      ).slice(0, 8)
    : [];

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const select = (symbol: string) => {
    onAdd(symbol.toUpperCase().trim());
    setQuery("");
    setOpen(false);
  };

  const handleSubmit = () => {
    const symbol = query.toUpperCase().trim();
    if (symbol && !existing.includes(symbol)) {
      select(symbol);
    }
  };

  return (
    <div className={styles.wrapper} ref={ref}>
      <div className={styles.inputRow}>
        <input
          className={styles.input}
          placeholder="Search or type any NSE symbol..."
          value={query}
          onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); handleSubmit(); } }}
          aria-label="Search stocks"
          aria-expanded={open && filtered.length > 0}
          role="combobox"
          aria-autocomplete="list"
        />
        {query.trim() && (
          <button className={styles.addBtn} onClick={handleSubmit} type="button">
            Add
          </button>
        )}
      </div>
      {open && filtered.length > 0 && (
        <ul className={styles.dropdown} role="listbox">
          {filtered.map((s) => (
            <li key={s.symbol} role="option" onClick={() => select(s.symbol)}>
              <strong>{s.symbol}</strong>
              <span className={styles.name}>{s.name}</span>
              <span className={styles.sector}>{s.industry}</span>
            </li>
          ))}
        </ul>
      )}
      {open && query.trim().length >= 2 && filtered.length === 0 && (
        <div className={styles.hint}>
          Press Enter or click Add to add <strong>{query.toUpperCase().trim()}</strong> — will be validated against NSE
        </div>
      )}
    </div>
  );
}
