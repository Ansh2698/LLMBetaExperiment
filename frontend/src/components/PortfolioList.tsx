import UploadConcall from "./UploadConcall";
import styles from "./PortfolioList.module.css";

interface Stock {
  symbol: string;
  companyName: string;
  industry: string;
  addedDate: string;
}

interface Props {
  stocks: Stock[];
  onRemove: (symbol: string) => void;
  loading: boolean;
}

export default function PortfolioList({ stocks, onRemove, loading }: Props) {
  if (loading) return <p className={styles.msg}>Loading...</p>;
  if (stocks.length === 0) return <p className={styles.msg}>No stocks tracked yet. Search above to add.</p>;

  return (
    <div className={styles.wrapper}>
    <table className={styles.table}>
      <thead>
        <tr>
          <th>Symbol</th>
          <th>Company</th>
          <th>Industry</th>
          <th>Added</th>
          <th>Concall</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {stocks.map((s) => (
          <tr key={s.symbol}>
            <td className={styles.symbol}>{s.symbol}</td>
            <td>{s.companyName}</td>
            <td><span className={styles.badge}>{s.industry}</span></td>
            <td>{s.addedDate}</td>
            <td><UploadConcall symbol={s.symbol} /></td>
            <td>
              <button
                className={styles.remove}
                onClick={() => onRemove(s.symbol)}
                aria-label={`Remove ${s.symbol}`}
              >
                ✕
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}
