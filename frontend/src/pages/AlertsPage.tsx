import { useState, useEffect, useCallback } from "react";
import type { AnalysisResult } from "../api/client";
import { listAnalysis } from "../api/client";
import AlertCard from "../components/AlertCard";
import FilterBar from "../components/FilterBar";
import StockDetail from "../components/StockDetail";
import PipelineStatus from "../components/PipelineStatus";
import ReanalyzeButton from "../components/ReanalyzeButton";

function today() {
  return new Date().toISOString().slice(0, 10);
}

const SEVERITY: Record<string, number> = { red: 0, yellow: 1, green: 2 };

export default function AlertsPage() {
  const [results, setResults] = useState<AnalysisResult[]>([]);
  const [filter, setFilter] = useState<"all" | "red" | "yellow" | "green">("all");
  const [date, setDate] = useState(today());
  const [selected, setSelected] = useState<AnalysisResult | null>(null);
  const [loading, setLoading] = useState(true);

  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listAnalysis(date);
      data.results.sort((a, b) => (SEVERITY[a.overallAlertLevel] ?? 3) - (SEVERITY[b.overallAlertLevel] ?? 3));
      setResults(data.results);
      setLastUpdated(data.lastUpdated || null);
    } catch {
      setResults([]);
    } finally {
      setLoading(false);
    }
  }, [date]);

  useEffect(() => { refresh(); }, [refresh]);

  const filtered = filter === "all" ? results : results.filter((r) => r.overallAlertLevel === filter);

  const counts = { red: 0, yellow: 0, green: 0 };
  results.forEach((r) => { if (r.overallAlertLevel in counts) counts[r.overallAlertLevel as keyof typeof counts]++; });

  return (
    <>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem" }}>
        <h2>Alerts</h2>
        <ReanalyzeButton />
      </div>
      <PipelineStatus date={date} count={results.length} lastUpdated={lastUpdated} />
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.5rem", fontSize: "0.8rem" }}>
        <span style={{ color: "#e53935", fontWeight: 600 }}>🔴 {counts.red}</span>
        <span style={{ color: "#f9a825", fontWeight: 600 }}>🟡 {counts.yellow}</span>
        <span style={{ color: "#43a047", fontWeight: 600 }}>🟢 {counts.green}</span>
      </div>
      <FilterBar active={filter} onFilter={setFilter} date={date} onDateChange={setDate} />
      {loading ? (
        <p style={{ color: "#777" }}>Loading...</p>
      ) : filtered.length === 0 ? (
        <p style={{ color: "#777" }}>No analysis results for this date.</p>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(320px, 100%), 1fr))", gap: "1rem" }}>
          {filtered.map((r) => (
            <AlertCard key={r.symbol} result={r} onClick={() => setSelected(r)} />
          ))}
        </div>
      )}
      {selected && <StockDetail result={selected} onClose={() => setSelected(null)} />}
    </>
  );
}
