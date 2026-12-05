export type Story = {
  id: number;
  time: string;
  timestamp?: string | number;
  isHistorical?: boolean;
  source: string;
  category: string;
  score: number;\n  scoring_model?: string;
  headline: string;
  summary: string;
  tickers: string[];
  breaking?: boolean;
  grouped?: number;
  source_url?: string;
  author?: string;
  platform?: string;
  verification_status?: string;
  related_coverage?: { id: string; source: string; title: string; url: string }[];
  coverage_count?: number;
  importance_breakdown?: Record<string, number>;
  topics?: string[];
  release_metrics?: {
    indicator?: string;
    source: string;
    status: string;
    reference_month?: string | null;
    nonfarm_payroll_change?: number | null;
    unemployment_rate_percent?: number | null;
    average_hourly_earnings_usd?: number | null;
    actual?: { month_over_month_percent?: number | null; year_over_year_percent?: number | null };
    previous?: { month_over_month_percent?: number; reference_month?: string } | null;
    revisions?: { reference_month: string; direction: string; revision: number; previous: number; revised: number }[];
    forecast?: number | null;
    forecast_status?: string;
  };
};

export const NEWS_CATEGORIES = [
  "All", "Finance", "Macro", "Business", "Crypto",
  "Stocks", "Politics", "Tech", "Social", "News",
];

export const stableStoryId = (value: string) => {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index++) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
};
