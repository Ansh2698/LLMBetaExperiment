interface Props {
  date: string;
  count: number;
  lastUpdated?: string | null;
}

function formatTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
  } catch {
    return iso;
  }
}

export default function PipelineStatus({ date, count, lastUpdated }: Props) {
  return (
    <p style={{ fontSize: "0.82rem", color: "#777", margin: "0 0 1rem" }}>
      Analysis date: {date} · {count} stock{count !== 1 ? "s" : ""}
      {lastUpdated && <> · Last updated: <strong>{formatTime(lastUpdated)} IST</strong></>}
    </p>
  );
}
