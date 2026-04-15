const API_BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");
const USE_LOCAL = !API_BASE;

interface Stock {
  symbol: string;
  companyName: string;
  industry: string;
  addedDate: string;
}

export interface AnalysisResult {
  symbol: string;
  date: string;
  overallAlertLevel: "green" | "yellow" | "red";
  summary: string;
  actionRecommendation: string;
  synthesizerResult?: {
    alert_reasoning?: string;
    decision?: string;
    signal_conflicts?: string;
    stage_assessment?: string;
    valuation_view?: string;
    key_risk?: string;
    key_catalyst?: string;
    data_quality_note?: string;
    watch_items?: string[];
    final_score?: number;
    confidence?: number;
    signal_scores?: Record<string, { score: number; weight: number; reasoning: string }>;
    trade_decision?: {
      action?: string;
      entry_price?: string;
      stop_loss?: string;
      target_price?: string;
      risk_reward?: string;
      confirmation_needed?: string;
      position_sizing?: string;
    };
    [key: string]: unknown;
  };
  promptResults: Record<string, PromptResult>;
  technicalData: Record<string, number>;
  valuationData?: Record<string, number>;
  dataCompleteness?: {
    price?: boolean;
    announcements?: boolean;
    concall?: boolean;
    valuation?: boolean;
    concallError?: string;
  };
  skippedPrompts?: Record<string, string>;
  pipelineError?: string;
}

export interface PromptResult {
  alert_level: string;
  summary: string;
  details: string;
  [key: string]: unknown;
}

// --- Local storage fallback for offline/dev mode ---

function localGet(): Stock[] {
  try { return JSON.parse(localStorage.getItem("sm_stocks") || "[]"); } catch { return []; }
}

function localSet(stocks: Stock[]) {
  localStorage.setItem("sm_stocks", JSON.stringify(stocks));
}

// --- API helpers ---

const API_KEY = import.meta.env.VITE_API_KEY ?? "";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(API_KEY ? { "x-api-key": API_KEY } : {}) },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(err.error ?? res.statusText);
  }
  return res.json();
}

// --- Portfolio API ---

export async function listStocks(): Promise<Stock[]> {
  if (USE_LOCAL) return localGet();
  const data = await request<{ stocks: Stock[] }>("/stocks");
  return data.stocks;
}

export async function addStock(symbol: string): Promise<Stock> {
  if (USE_LOCAL) {
    const { NSE_SYMBOLS } = await import("../data/nseSymbols");
    const info = NSE_SYMBOLS.find((s) => s.symbol === symbol);
    const stock: Stock = {
      symbol,
      companyName: info?.name ?? symbol,
      industry: info?.industry ?? "Unknown",
      addedDate: new Date().toISOString().slice(0, 10),
    };
    const stocks = localGet();
    if (!stocks.find((s) => s.symbol === symbol)) {
      stocks.push(stock);
      localSet(stocks);
    }
    return stock;
  }
  const data = await request<{ stock: Stock }>("/stocks", {
    method: "POST",
    body: JSON.stringify({ symbol }),
  });
  return data.stock;
}

export async function removeStock(symbol: string): Promise<void> {
  if (USE_LOCAL) {
    localSet(localGet().filter((s) => s.symbol !== symbol));
    return;
  }
  await request(`/stocks/${symbol}`, { method: "DELETE" });
}

// --- Analysis API ---

export async function listAnalysis(date?: string): Promise<{ results: AnalysisResult[]; date: string; lastUpdated?: string }> {
  if (USE_LOCAL) return { results: [], date: date || "", lastUpdated: undefined };
  const qs = date ? `?date=${date}` : "";
  const data = await request<{ results: AnalysisResult[]; date: string; lastUpdated?: string }>(`/analysis${qs}`);
  return data;
}

export async function getAnalysis(symbol: string): Promise<AnalysisResult> {
  return request<AnalysisResult>(`/analysis/${symbol}`);
}

export async function getAnalysisHistory(symbol: string, days = 30): Promise<AnalysisResult[]> {
  const data = await request<{ history: AnalysisResult[] }>(`/analysis/${symbol}?history=true&days=${days}`);
  return data.history;
}

export async function triggerAnalysis(): Promise<unknown> {
  if (USE_LOCAL) return { message: "Set VITE_API_URL to connect to backend" };
  return request("/analyze", { method: "POST" });
}

export async function uploadConcall(symbol: string, quarter: string, file: File): Promise<unknown> {
  const buffer = await file.arrayBuffer();
  const base64 = btoa(String.fromCharCode(...new Uint8Array(buffer)));
  return request("/upload", {
    method: "POST",
    body: JSON.stringify({ symbol, quarter, file: base64 }),
  });
}

export async function uploadProfile(symbol: string, type: "valuation" | "research", content: string): Promise<unknown> {
  return request("/profile", {
    method: "POST",
    body: JSON.stringify({ symbol, type, content }),
  });
}

export interface CompanyProfile {
  symbol: string;
  valuation?: Record<string, Record<string, number | null>>;
  buying_table?: Record<string, number>;
  guidance?: Record<string, string>;
  notes?: {
    capex_plans?: string[];
    acquisitions?: unknown[];
    management_guidance?: Record<string, unknown>;
    tracking_items?: string[];
    tax_notes?: string;
    key_assumptions?: string[];
  };
  business?: { overview?: string; founded?: string; headquarters?: string };
  segments?: { name: string; revenue_share?: string; growth_driver?: boolean; notes?: string }[];
  growth_triggers?: string[];
  competitive_advantages?: string[];
  investment_thesis?: string;
  management_track_record?: string;
}

export async function getProfile(symbol: string): Promise<CompanyProfile | null> {
  if (USE_LOCAL) return null;
  try {
    return await request<CompanyProfile>(`/profile/${symbol}`);
  } catch {
    return null;
  }
}
