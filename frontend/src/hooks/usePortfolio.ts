import { useState, useEffect, useCallback } from "react";
import { listStocks, addStock, removeStock } from "../api/client";

interface Stock {
  symbol: string;
  companyName: string;
  industry: string;
  addedDate: string;
}

export function usePortfolio() {
  const [stocks, setStocks] = useState<Stock[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setLoading(true);
      setStocks(await listStocks());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  const add = async (symbol: string) => {
    try {
      await addStock(symbol);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to add");
    }
  };

  const remove = async (symbol: string) => {
    try {
      await removeStock(symbol);
      setStocks((prev) => prev.filter((s) => s.symbol !== symbol));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to remove");
    }
  };

  return { stocks, loading, error, add, remove };
}
