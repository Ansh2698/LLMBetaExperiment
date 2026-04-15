import { useState, useEffect } from "react";
import type { AnalysisResult, CompanyProfile } from "../api/client";
import { getProfile } from "../api/client";
import UploadConcall from "./UploadConcall";
import UploadProfile from "./UploadProfile";
import ReanalyzeButton from "./ReanalyzeButton";
import styles from "./StockDetail.module.css";

interface Props {
  result: AnalysisResult;
  onClose: () => void;
}

function S({ children }: { children: React.ReactNode }) {
  return <span>{children}</span>;
}

function Collapsible({ title, icon, badge, badgeClass, defaultOpen = false, children }: {
  title: string; icon: string; badge?: string; badgeClass?: string; defaultOpen?: boolean; children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={`${styles.collapsible} ${open ? styles.collapsibleOpen : ""}`}>
      <button className={styles.collapsibleHeader} onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={styles.collapsibleTitle}>
          <span className={styles.collapsibleIcon}>{icon}</span>
          {title}
        </span>
        <span className={styles.collapsibleRight}>
          {badge && <span className={`${styles.miniBadge} ${badgeClass || ""}`}>{badge}</span>}
          <span className={`${styles.chevron} ${open ? styles.chevronOpen : ""}`}>›</span>
        </span>
      </button>
      {open && <div className={styles.collapsibleBody}>{children}</div>}
    </div>
  );
}

function DataCompletenessBar({ dc }: { dc: AnalysisResult["dataCompleteness"] }) {
  if (!dc) return null;
  const items = [
    { key: "price", ok: dc.price !== false, label: "Price" },
    { key: "announcements", ok: !!dc.announcements, label: "Announcements" },
    { key: "concall", ok: !!dc.concall, label: "Concall" },
    { key: "valuation", ok: !!dc.valuation, label: "Valuation" },
  ];
  const allOk = items.every((i) => i.ok);
  if (allOk) return null;
  return (
    <div className={styles.dataBar}>
      {items.map((i) => (
        <span key={i.key} className={i.ok ? styles.dataOk : styles.dataMissing}>
          {i.ok ? "✓" : "✗"} {i.label}
        </span>
      ))}
    </div>
  );
}

function TechSnapshot({ td, vd }: { td: Record<string, number>; vd?: Record<string, number> }) {
  if (!td || Object.keys(td).length === 0) return null;
  const price = Number(td.currentPrice);
  const dma = Number(td.dma200);
  const rsi = Number(td.rsi);
  const volToday = Number(td.volumeToday);
  const volAvg = Number(td.volumeAvg30d);
  const daysBelow = Number(td.daysBelowDma200 || 0);
  const stage = String(td.stage || "unknown");
  const aboveDma = price > dma;
  const pctFromDma = dma ? (((price - dma) / dma) * 100).toFixed(1) : "—";
  const volRatio = volAvg ? (volToday / volAvg).toFixed(1) : "—";

  return (
    <>
      <div className={styles.techGrid}>
        <div className={styles.techItem}><span className={styles.techLabel}>Price</span><span className={styles.techValue}>₹{price.toFixed(2)}</span></div>
        <div className={styles.techItem}><span className={styles.techLabel}>200 DMA</span><span className={`${styles.techValue} ${aboveDma ? styles.positive : styles.negative}`}>₹{dma.toFixed(0)} ({aboveDma ? "+" : ""}{pctFromDma}%)</span></div>
        <div className={styles.techItem}><span className={styles.techLabel}>RSI</span><span className={`${styles.techValue} ${rsi > 70 ? styles.negative : rsi < 30 ? styles.positive : ""}`}>{rsi.toFixed(0)}</span></div>
        <div className={styles.techItem}><span className={styles.techLabel}>Volume</span><span className={styles.techValue}>{volRatio}x avg</span></div>
        <div className={styles.techItem}><span className={styles.techLabel}>Stage</span><span className={styles.stageBadge}>{stage.replace("_", " ").toUpperCase()}</span></div>
        {daysBelow > 0 && <div className={styles.techItem}><span className={styles.techLabel}>Days Below DMA</span><span className={`${styles.techValue} ${daysBelow >= 2 ? styles.negative : ""}`}>{daysBelow} {daysBelow >= 2 ? "⚠" : ""}</span></div>}
      </div>
      {vd && Object.keys(vd).length > 0 && (
        <div className={styles.valGrid}>
          {vd.trailingPE != null && <S>PE: {Number(vd.trailingPE).toFixed(1)}</S>}
          {vd.enterpriseToEbitda != null && <S>EV/EBITDA: {Number(vd.enterpriseToEbitda).toFixed(1)}</S>}
          {vd.revenueGrowth != null && <S>Rev Growth: <span className={Number(vd.revenueGrowth) >= 0.2 ? styles.positive : styles.negative}>{(Number(vd.revenueGrowth) * 100).toFixed(0)}%</span></S>}
          {vd.earningsGrowth != null && <S>Earnings: <span className={Number(vd.earningsGrowth) >= 0.2 ? styles.positive : styles.negative}>{(Number(vd.earningsGrowth) * 100).toFixed(0)}%</span></S>}
          {vd.profitMargins != null && <S>Margin: {(Number(vd.profitMargins) * 100).toFixed(0)}%</S>}
          {vd.returnOnEquity != null && <S>ROE: {(Number(vd.returnOnEquity) * 100).toFixed(0)}%</S>}
          {vd.debtToEquity != null && <S>D/E: {Number(vd.debtToEquity).toFixed(1)}</S>}
          {vd.marketCap != null && <S>MCap: ₹{(Number(vd.marketCap) / 10000000).toFixed(0)} Cr</S>}
        </div>
      )}
    </>
  );
}

function str(v: unknown): string {
  if (v === null || v === undefined || v === "") return "";
  return String(v);
}

function ListItems({ items, className }: { items: unknown; className?: string }) {
  if (!Array.isArray(items) || items.length === 0) return null;
  return <ul className={className || styles.detailList}>{items.map((item: unknown, i: number) => <li key={i}>{typeof item === "object" ? JSON.stringify(item) : String(item)}</li>)}</ul>;
}

function LabelValue({ label, value, className }: { label: string; value: unknown; className?: string }) {
  const s = str(value);
  if (!s) return null;
  return <div className={styles.lv}><span className={`${styles.lvLabel} ${className || ""}`}>{label}</span><span className={styles.lvValue}>{s}</span></div>;
}

/* ─── Per-prompt detail renderers ─── */

function ConcallDetail({ pr }: { pr: Record<string, unknown> }) {
  const tone = pr.management_tone as Record<string, unknown> | undefined;
  const impact = pr.market_impact as Record<string, unknown> | undefined;
  const risks = pr.risks as Record<string, unknown> | undefined;
  return (
    <>
      <p className={styles.promptSummary}>{str(pr.summary)}</p>
      {tone && (
        <div className={styles.detailBlock}>
          <LabelValue label="Management Tone" value={str(tone.current)} />
          {tone.previous ? <LabelValue label="Previous Tone" value={str(tone.previous)} /> : null}
          {tone.change ? <LabelValue label="Tone Shift" value={str(tone.change)} className={styles.negative} /> : null}
          {tone.confidence_score ? <LabelValue label="Confidence" value={str(tone.confidence_score) + "/5"} /> : null}
        </div>
      )}
      <LabelValue label="Guidance" value={str(pr.guidance_status)} />
      {impact && <LabelValue label="Impact" value={`Short: ${str(impact.short_term)} · Medium: ${str(impact.medium_term)}`} />}
      {impact?.rationale && <p className={styles.rationale}>{str(impact.rationale)}</p>}
      {risks && Object.keys(risks).length > 0 && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>Risk Areas</span>
          {Object.entries(risks).filter(([, v]) => v).map(([k, v]) => (
            <LabelValue key={k} label={k.replace(/_/g, " ")} value={str(v)} />
          ))}
        </div>
      )}
      <LabelValue label="Strategic Shift" value={str(pr.strategic_shift)} />
      {pr.key_changes && <div className={styles.detailBlock}><span className={styles.detailBlockLabel}>Key Changes</span><ListItems items={pr.key_changes} /></div>}
      {pr.red_flags && (pr.red_flags as string[]).length > 0 && <div className={styles.flagBlock}><span className={styles.flagLabel}>🚩 Red Flags</span><ListItems items={pr.red_flags} /></div>}
      {pr.focus_areas && <div className={styles.detailBlock}><span className={styles.detailBlockLabel}>👁 Focus Areas</span><ListItems items={pr.focus_areas} /></div>}
    </>
  );
}

function AnnouncementDetail({ pr }: { pr: Record<string, unknown> }) {
  const orders = pr.order_analysis as Record<string, unknown> | undefined;
  const legal = pr.legal_regulatory as Record<string, unknown> | undefined;
  const impact = pr.market_impact as Record<string, unknown> | undefined;
  const events = pr.events as Array<Record<string, unknown>> | undefined;
  return (
    <>
      <p className={styles.promptSummary}>{str(pr.summary)}</p>
      <LabelValue label="Sentiment" value={str(pr.overall_sentiment)} />
      {impact && <LabelValue label="Impact" value={`Short: ${str(impact.short_term)} · Medium: ${str(impact.medium_term)}`} />}
      {impact?.rationale && <p className={styles.rationale}>{str(impact.rationale)}</p>}
      {orders && (orders.total_orders_detected as number) > 0 && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>📦 Orders</span>
          <LabelValue label="Count" value={str(orders.total_orders_detected)} />
          <LabelValue label="Significance" value={str(orders.significance)} />
          <LabelValue label="Execution Risk" value={str(orders.execution_risk)} />
        </div>
      )}
      {events && events.length > 0 && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>Material Events</span>
          {events.slice(0, 5).map((ev, i) => (
            <div key={i} className={styles.eventItem}>
              <span className={styles.eventType}>{str(ev.type)}</span>
              <span className={styles.eventDesc}>{str(ev.description)}</span>
              {ev.materiality ? <span className={styles.eventMeta}>{str(ev.materiality)}</span> : null}
            </div>
          ))}
        </div>
      )}
      {legal && str(legal.risk_level) !== "low" && (
        <div className={styles.flagBlock}>
          <span className={styles.flagLabel}>⚖️ Legal / Regulatory</span>
          <LabelValue label="Risk" value={str(legal.risk_level)} />
          <LabelValue label="Status" value={str(legal.status)} />
          <ListItems items={legal.issues} />
        </div>
      )}
      {pr.red_flags && (pr.red_flags as string[]).length > 0 && <div className={styles.flagBlock}><span className={styles.flagLabel}>🚩 Red Flags</span><ListItems items={pr.red_flags} /></div>}
    </>
  );
}

function TechnicalDetail({ pr }: { pr: Record<string, unknown> }) {
  const trend = pr.trend as Record<string, unknown> | undefined;
  const momentum = pr.momentum as Record<string, unknown> | undefined;
  const volume = pr.volume as Record<string, unknown> | undefined;
  const confluence = pr.confluence as Record<string, unknown> | undefined;
  const signal = pr.technical_signal as Record<string, unknown> | undefined;
  return (
    <>
      <p className={styles.promptSummary}>{str(pr.summary)}</p>
      {trend && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>Trend</span>
          <LabelValue label="Direction" value={str(trend.direction)} />
          <LabelValue label="Strength" value={str(trend.strength)} />
          <LabelValue label="vs 200 DMA" value={str(trend.price_vs_200dma)} />
        </div>
      )}
      {momentum && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>Momentum</span>
          <LabelValue label="RSI Signal" value={str(momentum.signal)} />
          <LabelValue label="Strength" value={str(momentum.momentum_strength)} />
        </div>
      )}
      {volume && <LabelValue label="Volume" value={`${str(volume.status)} — ${str(volume.signal)}`} />}
      {confluence && <LabelValue label="Confluence" value={`${str(confluence.signal_alignment)} — ${str(confluence.overall_setup).replace(/_/g, " ")}`} />}
      {signal && <LabelValue label="Signal" value={`${str(signal.action).toUpperCase()} (${str(signal.short_term_outlook)}, conf: ${str(signal.confidence)})`} />}
      {pr.risk_factors && (pr.risk_factors as string[]).length > 0 && <div className={styles.flagBlock}><span className={styles.flagLabel}>⚠️ Risk Factors</span><ListItems items={pr.risk_factors} /></div>}
    </>
  );
}

function PolicyDetail({ pr }: { pr: Record<string, unknown> }) {
  const impact = pr.market_impact as Record<string, unknown> | undefined;
  const macro = pr.macro_trends as Record<string, unknown> | undefined;
  const events = pr.policy_events as Array<Record<string, unknown>> | undefined;
  return (
    <>
      <p className={styles.promptSummary}>{str(pr.summary)}</p>
      <LabelValue label="Direction" value={str(pr.overall_policy_direction)} />
      {impact && <LabelValue label="Impact" value={`Short: ${str(impact.short_term)} · Medium: ${str(impact.medium_term)}`} />}
      {impact?.rationale && <p className={styles.rationale}>{str(impact.rationale)}</p>}
      {macro && Object.keys(macro).length > 0 && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>Macro</span>
          {Object.entries(macro).filter(([, v]) => v).map(([k, v]) => (
            <LabelValue key={k} label={k.replace(/_/g, " ")} value={str(v)} />
          ))}
        </div>
      )}
      {events && events.length > 0 && (
        <div className={styles.detailBlock}>
          <span className={styles.detailBlockLabel}>Policy Events</span>
          {events.slice(0, 5).map((ev, i) => (
            <div key={i} className={styles.eventItem}>
              <span className={styles.eventType}>{str(ev.type)}</span>
              <span className={styles.eventDesc}>{str(ev.description)}</span>
              <span className={styles.eventMeta}>{str(ev.impact_direction)} · {str(ev.magnitude)}</span>
            </div>
          ))}
        </div>
      )}
      {pr.policy_risks && (pr.policy_risks as string[]).length > 0 && <div className={styles.flagBlock}><span className={styles.flagLabel}>Risks</span><ListItems items={pr.policy_risks} /></div>}
      {pr.policy_opportunities && (pr.policy_opportunities as string[]).length > 0 && <div className={styles.detailBlock}><span className={`${styles.detailBlockLabel} ${styles.positive}`}>Opportunities</span><ListItems items={pr.policy_opportunities} /></div>}
    </>
  );
}

const PROMPT_META: Record<string, { label: string; icon: string }> = {
  concall_comparison: { label: "Concall Analysis", icon: "🎙" },
  announcement_check: { label: "Announcements", icon: "📢" },
  technical_analysis: { label: "Technical Analysis", icon: "📊" },
  policy_impact: { label: "Policy & Macro", icon: "🏛" },
};

function _isPolicyEmpty(pr: Record<string, unknown>): boolean {
  const summary = str(pr.summary).toLowerCase();
  if (summary.includes("no material policy") || summary.includes("no policy") || summary.includes("no information provided")) return true;
  const macro = pr.macro_trends as Record<string, unknown> | undefined;
  if (macro && Object.values(macro).every(v => str(v).toLowerCase().includes("no information"))) return true;
  return false;
}

function PromptSection({ id, pr }: { id: string; pr: Record<string, unknown> }) {
  const alert = str(pr.alert_level);
  const meta = PROMPT_META[id] || { label: id.replace(/_/g, " "), icon: "📋" };

  // Hide policy section when there's no real content
  if (id === "policy_impact" && _isPolicyEmpty(pr)) return null;

  return (
    <Collapsible title={meta.label} icon={meta.icon} badge={alert} badgeClass={styles[alert]}>
      {id === "concall_comparison" && <ConcallDetail pr={pr} />}
      {id === "announcement_check" && <AnnouncementDetail pr={pr} />}
      {id === "technical_analysis" && <TechnicalDetail pr={pr} />}
      {id === "policy_impact" && <PolicyDetail pr={pr} />}
      {!["concall_comparison", "announcement_check", "technical_analysis", "policy_impact"].includes(id) && (
        <p className={styles.promptSummary}>{str(pr.summary)}</p>
      )}
    </Collapsible>
  );
}

export default function StockDetail({ result, onClose }: Props) {
  const level = result.overallAlertLevel || "green";
  const synth = result.synthesizerResult || {};
  const [profile, setProfile] = useState<CompanyProfile | null>(null);

  useEffect(() => {
    getProfile(result.symbol).then(setProfile);
  }, [result.symbol]);

  return (
    <div className={styles.overlay} onClick={onClose}>
      <div className={styles.panel} onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className={styles.header}>
          <div className={styles.headerLeft}>
            <h2 className={styles.title}>{result.symbol}</h2>
            <span className={`${styles.badge} ${styles[level]}`}>
              {level === "red" ? "EXIT" : level === "yellow" ? "WATCH" : "ACCUMULATE"}
            </span>
            {synth.confidence != null && (
              <span className={styles.confidence}>{(Number(synth.confidence) * 100).toFixed(0)}% conf</span>
            )}
          </div>
          <button className={styles.close} onClick={onClose} aria-label="Close">×</button>
        </div>

        <DataCompletenessBar dc={result.dataCompleteness} />

        {/* Verdict */}
        <div className={`${styles.verdict} ${styles[`verdict_${level}`]}`}>
          <div className={styles.verdictHeader}>
            <span className={styles.verdictIcon}>{level === "red" ? "🔴" : level === "yellow" ? "🟡" : "🟢"}</span>
            <span className={styles.verdictDecision}>{synth.decision || (level === "red" ? "EXIT" : level === "yellow" ? "WATCH" : "BUY")}</span>
            {synth.final_score != null && <span className={styles.verdictScore}>Score: {Number(synth.final_score).toFixed(2)}</span>}
          </div>
          <p className={styles.verdictText}>{result.actionRecommendation || "No recommendation"}</p>
          {synth.alert_reasoning && <p className={styles.reasoningText}>{String(synth.alert_reasoning)}</p>}
        </div>

        {/* Trade Setup */}
        {synth.trade_decision && (
          <Collapsible title="Trade Setup" icon="🎯" defaultOpen>
            <div className={styles.techGrid}>
              {synth.trade_decision.entry_price && <div className={styles.techItem}><span className={styles.techLabel}>Entry</span><span className={styles.techValue}>{String(synth.trade_decision.entry_price)}</span></div>}
              {synth.trade_decision.stop_loss && <div className={styles.techItem}><span className={styles.techLabel}>Stop Loss</span><span className={`${styles.techValue} ${styles.negative}`}>{String(synth.trade_decision.stop_loss)}</span></div>}
              {synth.trade_decision.target_price && <div className={styles.techItem}><span className={styles.techLabel}>Target</span><span className={`${styles.techValue} ${styles.positive}`}>{String(synth.trade_decision.target_price)}</span></div>}
              {synth.trade_decision.risk_reward && <div className={styles.techItem}><span className={styles.techLabel}>Risk:Reward</span><span className={styles.techValue}>{String(synth.trade_decision.risk_reward)}</span></div>}
              {synth.trade_decision.position_sizing && <div className={styles.techItem}><span className={styles.techLabel}>Position</span><span className={styles.techValue}>{String(synth.trade_decision.position_sizing)}</span></div>}
            </div>
            {synth.trade_decision.confirmation_needed && <p className={styles.rationale}>⏳ {String(synth.trade_decision.confirmation_needed)}</p>}
          </Collapsible>
        )}

        {/* Signal Scores */}
        {synth.signal_scores && (
          <Collapsible title="Signal Scores" icon="⚖️">
            <div className={styles.scoreGrid}>
              {Object.entries(synth.signal_scores).map(([k, v]) => {
                const s = v as { score?: number; weight?: number; reasoning?: string };
                if (!s || s.score == null) return null;
                const score = Number(s.score);
                const pct = Math.abs(score) * 100;
                return (
                  <div key={k} className={styles.scoreRow}>
                    <div className={styles.scoreHeader}>
                      <span className={styles.scoreLabel}>{k}</span>
                      <span className={`${styles.scoreValue} ${score > 0 ? styles.positive : score < 0 ? styles.negative : ""}`}>
                        {score > 0 ? "+" : ""}{score.toFixed(2)}
                      </span>
                    </div>
                    <div className={styles.scoreBarTrack}>
                      <div className={`${styles.scoreBarFill} ${score > 0 ? styles.scoreBarPositive : styles.scoreBarNegative}`} style={{ width: `${pct}%` }} />
                    </div>
                    {s.reasoning && <span className={styles.scoreReason}>{String(s.reasoning).slice(0, 100)}</span>}
                  </div>
                );
              })}
            </div>
          </Collapsible>
        )}

        {/* Thesis */}
        <Collapsible title="Investment Thesis" icon="💡" defaultOpen>
          <p className={styles.thesisText}>{result.summary || "No summary"}</p>
        </Collapsible>

        {/* Signal Conflicts */}
        {synth.signal_conflicts && String(synth.signal_conflicts) !== "None — signals aligned" && (
          <div className={styles.conflictBox}>⚡ {String(synth.signal_conflicts)}</div>
        )}

        {/* Key Signals */}
        <div className={styles.keySignals}>
          {synth.stage_assessment && <LabelValue label="Stage" value={String(synth.stage_assessment)} />}
          {synth.valuation_view && <LabelValue label="Valuation" value={String(synth.valuation_view)} />}
          {synth.valuation_analysis != null && (() => {
            const va = synth.valuation_analysis as Record<string, unknown>;
            const fy27 = va.fy27 as Record<string, unknown> | undefined;
            const fy28 = va.fy28 as Record<string, unknown> | undefined;
            const fy26 = va.fy26 as Record<string, unknown> | undefined;
            const ttmFy26 = va.ttm_fy26 as Record<string, unknown> | undefined;
            const hasForward = fy27 || fy28 || fy26;
            // Fallback for old format
            if (!hasForward && va.calculation) {
              return (
                <div className={styles.detailBlock}>
                  <span className={styles.detailBlockLabel}>📐 Valuation ({String(va.method || "?")} method)</span>
                  <p className={styles.rationale}>{String(va.method_reason || "")}</p>
                  <p style={{ fontSize: "0.8rem", color: "#334155", lineHeight: 1.7, whiteSpace: "pre-wrap", background: "#f8fafc", padding: "0.5rem 0.7rem", borderRadius: 8, margin: "0.3rem 0" }}>
                    {String(va.calculation)}
                  </p>
                </div>
              );
            }
            if (!hasForward) return null;
            return (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>📐 Forward Valuation — {String(va.method || "?")} method</span>
                <p className={styles.rationale}>{String(va.method_reason || "")}</p>
                {(() => {
                  const mg = va.management_guidance as Record<string, unknown> | undefined;
                  if (!mg) return null;
                  const fields = [
                    ["Revenue", mg.revenue],
                    ["EBITDA Margin", mg.ebitda_margin],
                    ["PAT Growth", mg.pat_growth],
                    ["Capex", mg.capex],
                    ["Other", mg.other],
                  ].filter(([, v]) => v && String(v).trim());
                  if (fields.length === 0) return <p className={styles.rationale}>⚠️ No management guidance available — using trailing growth with haircut</p>;
                  return (
                    <div className={styles.guidanceCard} style={{ marginBottom: "0.5rem" }}>
                      <div className={styles.guidanceCardTitle}>📊 Management Guidance {mg.source ? `(${String(mg.source)})` : ""} {mg.reliability ? `· Reliability: ${String(mg.reliability)}` : ""}</div>
                      {fields.map(([label, val]) => (
                        <div key={String(label)} className={styles.guidanceRow}><strong>{String(label)}:</strong> {String(val)}</div>
                      ))}
                    </div>
                  );
                })()}
                <table className={styles.profileTable}>
                  <thead>
                    <tr>
                      <th style={{ textAlign: "left" }}></th>
                      <th>FY26{ttmFy26 ? "" : "E"}</th>
                      {fy27 && <th>FY27E</th>}
                      {fy28 && <th>FY28E</th>}
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>{va.method === "EV_EBITDA" ? "EBITDA" : va.method === "PB" ? "Book Value" : "PAT"}</td>
                      <td>{ttmFy26 ? String((ttmFy26 as Record<string, unknown>).metric_value || "—") : "—"}</td>
                      {fy27 && <td>{String((fy27 as Record<string, unknown>).estimated_metric || "—")}</td>}
                      {fy28 && <td>{String((fy28 as Record<string, unknown>).estimated_metric || "—")}</td>}
                    </tr>
                    <tr>
                      <td>Basis</td>
                      <td style={{ fontSize: "0.7rem", color: "#64748b" }}>{ttmFy26 ? (() => {
                        const t = ttmFy26 as Record<string, unknown>;
                        const conf = String(t.confidence || "");
                        const confColor = conf.includes("HIGH") ? "#16a34a" : conf.includes("MEDIUM") ? "#f59e0b" : "#dc2626";
                        return <><span style={{ color: confColor, fontWeight: 600 }}>{conf}</span>{t.quarters_actual != null && <> · {String(t.quarters_actual)}Q actual, {String(t.quarters_estimated || 0)}Q est</>}{t.estimation_method && <> · {String(t.estimation_method)}</>}</>;
                      })() : "—"}</td>
                      {fy27 && <td style={{ fontSize: "0.7rem", color: "#64748b" }}>{String((fy27 as Record<string, unknown>).metric_reasoning || "—")}</td>}
                      {fy28 && <td style={{ fontSize: "0.7rem", color: "#64748b" }}>{String((fy28 as Record<string, unknown>).metric_reasoning || "—")}</td>}
                    </tr>
                    <tr>
                      <td>Fair Multiple</td>
                      <td colSpan={fy27 && fy28 ? 2 : 1} style={{ textAlign: "center", fontWeight: 700, color: "#6366f1" }}>{String(va.fair_multiple || "—")}</td>
                    </tr>
                    <tr style={{ fontWeight: 700 }}>
                      <td>Fair Value</td>
                      <td>{String(va.current_price || "—")}</td>
                      {fy27 && <td className={String((fy27 as Record<string, unknown>).upside_downside || "").startsWith("+") ? styles.positive : styles.negative}>{String((fy27 as Record<string, unknown>).fair_value_per_share || "—")}</td>}
                      {fy28 && <td className={String((fy28 as Record<string, unknown>).upside_downside || "").startsWith("+") ? styles.positive : styles.negative}>{String((fy28 as Record<string, unknown>).fair_value_per_share || "—")}</td>}
                    </tr>
                    <tr>
                      <td>Upside/Downside</td>
                      <td>—</td>
                      {fy27 && <td className={String((fy27 as Record<string, unknown>).upside_downside || "").startsWith("+") ? styles.positive : styles.negative} style={{ fontWeight: 700 }}>{String((fy27 as Record<string, unknown>).upside_downside || "—")}</td>}
                      {fy28 && <td className={String((fy28 as Record<string, unknown>).upside_downside || "").startsWith("+") ? styles.positive : styles.negative} style={{ fontWeight: 700 }}>{String((fy28 as Record<string, unknown>).upside_downside || "—")}</td>}
                    </tr>
                  </tbody>
                </table>
                {va.summary != null && <p style={{ fontSize: "0.8rem", color: "#334155", marginTop: "0.5rem", lineHeight: 1.6, fontWeight: 500 }}>💡 {String(va.summary)}</p>}
                {va.verdict != null && (
                  <div style={{ marginTop: "0.4rem" }}>
                    <span className={styles.stageBadge}>{String(va.verdict).replace(/_/g, " ").toUpperCase()}</span>
                  </div>
                )}
              </div>
            );
          })()}
          {synth.key_catalyst && <LabelValue label="🚀 Catalyst" value={String(synth.key_catalyst)} className={styles.positive} />}
          {synth.key_risk && <LabelValue label="🚩 Risk" value={String(synth.key_risk)} className={styles.negative} />}
        </div>

        {/* Technical + Valuation */}
        <Collapsible title="Technical & Valuation" icon="📈">
          <TechSnapshot td={result.technicalData} vd={result.valuationData} />
        </Collapsible>

        {/* Detailed Analysis */}
        {Object.entries(result.promptResults || {}).map(([id, pr]) => (
          <PromptSection key={id} id={id} pr={pr as Record<string, unknown>} />
        ))}

        {/* Watch Items */}
        {synth.watch_items && Array.isArray(synth.watch_items) && synth.watch_items.length > 0 && (
          <Collapsible title="Watch Next" icon="👁">
            <ListItems items={synth.watch_items} />
          </Collapsible>
        )}

        {synth.data_quality_note && <p className={styles.dataNote}>ℹ️ {String(synth.data_quality_note)}</p>}

        {/* Your Model & Research */}
        {profile && (
          <Collapsible title="Your Model & Research" icon="📋" defaultOpen>
            {/* Profile completeness */}
            <div className={styles.dataBar}>
              <span className={profile.valuation && Object.keys(profile.valuation).length > 0 ? styles.dataOk : styles.dataMissing}>
                {profile.valuation && Object.keys(profile.valuation).length > 0 ? "✓" : "✗"} Valuation Sheet
              </span>
              <span className={profile.business?.overview ? styles.dataOk : styles.dataMissing}>
                {profile.business?.overview ? "✓" : "✗"} Research Doc
              </span>
            </div>

            {/* Investment thesis */}
            {profile.investment_thesis && (
              <div className={styles.thesisBox}>💡 {profile.investment_thesis}</div>
            )}

            {/* Valuation projections */}
            {profile.valuation && Object.keys(profile.valuation).length > 0 && (() => {
              const years = Object.keys(profile.valuation!.sales || profile.valuation!.net_profit || {}).sort();
              return (
                <div className={styles.detailBlock}>
                  <span className={styles.detailBlockLabel}>Valuation Projections (₹ Cr)</span>
                  <table className={styles.profileTable}>
                    <thead>
                      <tr>
                        <th>Metric</th>
                        {years.map(y => <th key={y}>{y}</th>)}
                      </tr>
                    </thead>
                    <tbody>
                      {(["sales", "opm", "net_profit", "pe", "share_price", "pat_growth"] as const).map(metric => {
                        const data = profile.valuation?.[metric];
                        if (!data) return null;
                        const labels: Record<string, string> = { sales: "Sales", opm: "OPM %", net_profit: "Net Profit", pe: "PE", share_price: "Share Price", pat_growth: "PAT Growth" };
                        const fmt = (v: number | null) => {
                          if (v == null) return "—";
                          if (metric === "opm" || metric === "pat_growth") return `${v}%`;
                          if (metric === "pe") return `${v}x`;
                          return v >= 1000 ? `${(v / 1000).toFixed(1)}K` : String(v);
                        };
                        return (
                          <tr key={metric}>
                            <td>{labels[metric]}</td>
                            {years.map(y => <td key={y}>{fmt(data[y])}</td>)}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              );
            })()}

            {/* Buying prices */}
            {profile.buying_table && Object.keys(profile.buying_table).length > 0 && (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>Buying Prices by CAGR</span>
                <div className={styles.techGrid}>
                  {Object.entries(profile.buying_table).sort(([,a],[,b]) => Number(b) - Number(a)).map(([cagr, price]) => (
                    <div key={cagr} className={styles.techItem}>
                      <span className={styles.techLabel}>{cagr} CAGR</span>
                      <span className={styles.techValue}>₹{Number(price).toLocaleString("en-IN")}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Business overview */}
            {profile.business?.overview && (
              <LabelValue label="Business" value={profile.business.overview} />
            )}

            {/* Segments */}
            {profile.segments && profile.segments.length > 0 && (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>Revenue Segments</span>
                {profile.segments.map((s, i) => (
                  <div key={i} className={styles.segmentItem}>
                    <span className={styles.segmentName}>{s.name}</span>
                    {s.revenue_share && s.revenue_share !== "Not specified" && <span className={styles.segmentShare}>{s.revenue_share}</span>}
                    {s.notes && <span className={styles.segmentNotes}>— {s.notes}</span>}
                  </div>
                ))}
              </div>
            )}

            {/* Growth triggers */}
            {profile.growth_triggers && profile.growth_triggers.length > 0 && (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>🚀 Growth Triggers</span>
                <ListItems items={profile.growth_triggers} />
              </div>
            )}

            {/* Competitive advantages */}
            {profile.competitive_advantages && profile.competitive_advantages.length > 0 && (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>🏰 Competitive Advantages</span>
                <ListItems items={profile.competitive_advantages} />
              </div>
            )}

            {/* Management guidance */}
            {profile.notes?.management_guidance && (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>Management Guidance</span>
                <div className={styles.guidanceGrid}>
                  {Object.entries(profile.notes.management_guidance).map(([k, v]) => (
                    <div key={k} className={styles.guidanceCard}>
                      <div className={styles.guidanceCardTitle}>{k.replace(/_/g, " ")}</div>
                      {typeof v === "object" && v !== null ? (
                        Object.entries(v as Record<string, unknown>).map(([gk, gv]) => (
                          <div key={gk} className={styles.guidanceRow}>
                            <strong>{gk.replace(/_/g, " ")}:</strong> {typeof gv === "object" ? Object.entries(gv as Record<string, string>).map(([k2, v2]) => `${k2}: ${v2}`).join(" · ") : String(gv)}
                          </div>
                        ))
                      ) : (
                        <div className={styles.guidanceRow}>{String(v)}</div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Tracking items */}
            {profile.notes?.tracking_items && profile.notes.tracking_items.length > 0 && (
              <div className={styles.detailBlock}>
                <span className={styles.detailBlockLabel}>👁 Tracking</span>
                <ListItems items={profile.notes.tracking_items} />
              </div>
            )}
          </Collapsible>
        )}

        <div className={styles.actions}>
          <ReanalyzeButton symbol={result.symbol} />
          <UploadConcall symbol={result.symbol} />
        </div>
        <div className={styles.actions}>
          <UploadProfile symbol={result.symbol} />
        </div>
      </div>
    </div>
  );
}
