import { useState, useRef } from "react";
import { uploadProfile } from "../api/client";

interface Props {
  symbol: string;
}

export default function UploadProfile({ symbol }: Props) {
  const [status, setStatus] = useState<"idle" | "uploading" | "done" | "error">("idle");
  const [msg, setMsg] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const [docType, setDocType] = useState<"valuation" | "research">("valuation");

  const handleUpload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) return;

    setStatus("uploading");
    try {
      const text = await file.text();
      await uploadProfile(symbol, docType, text);
      setStatus("done");
      setMsg(`${docType === "valuation" ? "Valuation model" : "Research doc"} uploaded`);
      setTimeout(() => { setStatus("idle"); setMsg(""); }, 3000);
    } catch {
      setStatus("error");
      setMsg("Upload failed");
      setTimeout(() => { setStatus("idle"); setMsg(""); }, 3000);
    }
  };

  return (
    <div style={{ display: "flex", gap: "0.4rem", alignItems: "center", flexWrap: "wrap" }}>
      <select
        value={docType}
        onChange={(e) => setDocType(e.target.value as "valuation" | "research")}
        style={{
          padding: "0.35rem 0.5rem", borderRadius: 6, border: "1px solid #e2e8f0",
          fontSize: "0.78rem", fontFamily: "inherit", color: "#334155", background: "#fff",
        }}
      >
        <option value="valuation">Valuation CSV</option>
        <option value="research">Research Doc</option>
      </select>
      <input
        ref={fileRef}
        key={docType}
        type="file"
        accept={docType === "valuation" ? ".csv,.tsv,.txt" : ".txt,.md,.html,.htm"}
        style={{ fontSize: "0.75rem", maxWidth: 160 }}
      />
      <button
        onClick={handleUpload}
        disabled={status === "uploading"}
        style={{
          padding: "0.4rem 0.7rem", border: "none", borderRadius: 6,
          fontSize: "0.78rem", fontWeight: 600, fontFamily: "inherit",
          color: "#fff", cursor: status === "uploading" ? "wait" : "pointer",
          background: status === "done" ? "#16a34a" : status === "error" ? "#dc2626" : "#6366f1",
        }}
      >
        {status === "uploading" ? "Uploading..." : status === "done" ? "✅" : status === "error" ? "❌" : "Upload Profile"}
      </button>
      {msg && <span style={{ fontSize: "0.72rem", color: "#64748b" }}>{msg}</span>}
    </div>
  );
}
