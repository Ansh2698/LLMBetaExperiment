import type { AnalysisResult } from "../api/client";
import styles from "./AlertCard.module.css";

interface Props {
  result: AnalysisResult;
  onClick: () => void;
}

export default function AlertCard({ result, onClick }: Props) {
  const level = result.overallAlertLevel || "green";
  const dc = result.dataCompleteness;
  const missingData = dc && (!dc.concall || !dc.valuation);
  const td = result.technicalData || {};
  const synth = result.synthesizerResult || {};

  const price = td.currentPrice != null ? Number(td.currentPrice) : null;
  const dma = td.dma200 != null ? Number(td.dma200) : null;
  const rsi = td.rsi != null ? Number(td.rsi) : null;
  const stage = td.stage ? String(td.stage).replace("_", " ").toUpperCase() : null;

  return (
    <div className={`${styles.card} ${styles[level]}`} onClick={onClick} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onClick()}>
      <div className={styles.header}>
        <span className={styles.symbol}>{result.symbol}</span>
        <span className={`${styles.badge} ${styles[level]}`}>
          {level === "red" ? "EXIT" : level === "yellow" ? "WATCH" : "BUY"}
        </span>
      </div>

      {price != null && (
        <div className={styles.techRow}>
          <span>₹{price.toFixed(0)}</span>
          {dma != null && <span className={price > dma ? styles.above : styles.below}>DMA: ₹{dma.toFixed(0)}</span>}
          {rsi != null && <span>RSI: {rsi.toFixed(0)}</span>}
          {stage && <span className={styles.stage}>{stage}</span>}
        </div>
      )}

      <p className={styles.action}>
        {result.actionRecommendation
          ? result.actionRecommendation.length > 120
            ? result.actionRecommendation.slice(0, 120) + "…"
            : result.actionRecommendation
          : result.summary
            ? result.summary.length > 120
              ? result.summary.slice(0, 120) + "…"
              : result.summary
            : "No analysis yet"}
      </p>

      {(synth.key_risk || synth.key_catalyst) && (
        <div className={styles.keyLine}>
          {synth.key_catalyst && <span className={styles.catalyst}>🚀 {String(synth.key_catalyst).slice(0, 60)}</span>}
          {synth.key_risk && <span className={styles.risk}>🚩 {String(synth.key_risk).slice(0, 60)}</span>}
        </div>
      )}

      {missingData && (
        <div className={styles.dataWarning}>⚠️ Partial data</div>
      )}
    </div>
  );
}
