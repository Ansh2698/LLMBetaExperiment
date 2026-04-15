import { useState, useEffect, useRef } from "react";
import { triggerAnalysis } from "../api/client";

interface Props {
  symbol?: string;
}

export default function ReanalyzeButton({ symbol }: Props) {
  const [status, setStatus] = useState<"idle" | "running" | "done" | "failed">("idle");
  const [elapsed, setElapsed] = useState(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (status === "running") {
      setElapsed(0);
      timer.current = setInterval(() => setElapsed((e) => e + 1), 1000);
    } else if (timer.current) {
      clearInterval(timer.current);
    }
    return () => { if (timer.current) clearInterval(timer.current); };
  }, [status]);

  // Auto-mark done after ~4 min (typical pipeline duration)
  useEffect(() => {
    if (status === "running" && elapsed >= 240) setStatus("done");
  }, [status, elapsed]);

  const run = async () => {
    setStatus("running");
    try {
      await triggerAnalysis();
    } catch {
      setStatus("failed");
    }
  };

  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  if (status === "done") {
    return (
      <button onClick={() => window.location.reload()} style={btnStyle("#16a34a")}>
        ✅ Pipeline complete — Click to refresh
      </button>
    );
  }
  if (status === "failed") {
    return (
      <button onClick={() => setStatus("idle")} style={btnStyle("#dc2626")}>
        ❌ Failed — Click to retry
      </button>
    );
  }
  if (status === "running") {
    return (
      <button disabled style={btnStyle("#6366f1", 0.85)}>
        ⏳ Pipeline running... {fmt(elapsed)}
      </button>
    );
  }
  return (
    <button onClick={run} style={btnStyle("#0f172a")}>
      🔄 {symbol ? `Re-analyze ${symbol}` : "Re-analyze All"}
    </button>
  );
}

function btnStyle(bg: string, opacity = 1): React.CSSProperties {
  return {
    padding: "0.5rem 1rem", border: "none", borderRadius: 8,
    cursor: opacity < 1 ? "wait" : "pointer", fontSize: "0.82rem",
    fontWeight: 600, fontFamily: "inherit", color: "#fff",
    background: bg, opacity, transition: "all 0.15s",
  };
}
