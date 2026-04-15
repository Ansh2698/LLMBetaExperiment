import { useState, useRef } from "react";
import { uploadConcall } from "../api/client";

interface Props {
  symbol: string;
}

export default function UploadConcall({ symbol }: Props) {
  const [status, setStatus] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFile = async (file: File) => {
    setStatus("Uploading...");
    try {
      await uploadConcall(symbol, "", file);
      setStatus("Uploaded ✓");
    } catch {
      setStatus("Upload failed");
    }
  };

  return (
    <label
      style={{ padding: "0.4rem 0.75rem", border: "1px solid #ccc", borderRadius: 6, cursor: "pointer", fontSize: "0.82rem", background: "#fff" }}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) handleFile(f); }}
    >
      {status || "Upload Concall PDF"}
      <input
        ref={inputRef}
        type="file"
        accept=".pdf"
        hidden
        onChange={(e) => { const f = e.target.files?.[0]; if (f) handleFile(f); }}
      />
    </label>
  );
}
