import { useState } from "react";
import DashboardLayout from "./components/DashboardLayout";
import StockSearch from "./components/StockSearch";
import PortfolioList from "./components/PortfolioList";
import AlertsPage from "./pages/AlertsPage";
import { usePortfolio } from "./hooks/usePortfolio";

function App() {
  const [page, setPage] = useState<"portfolio" | "alerts">("portfolio");
  const { stocks, loading, error, add, remove } = usePortfolio();

  return (
    <DashboardLayout page={page} onNavigate={setPage}>
      {page === "portfolio" ? (
        <>
          <h2>Portfolio</h2>
          {error && <p style={{ color: "#c00" }}>{error}</p>}
          <StockSearch onAdd={add} existing={stocks.map((s) => s.symbol)} />
          <PortfolioList stocks={stocks} onRemove={remove} loading={loading} />
        </>
      ) : (
        <AlertsPage />
      )}
    </DashboardLayout>
  );
}

export default App;
