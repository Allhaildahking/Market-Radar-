export type Story = {
  id: number;
  time: string;
  timestamp?: string | number;
  isHistorical?: boolean;
  source: string;
  category: string;
  score: number;
  scoring_model?: string;
  headline: string;
  summary: string;
  tickers: string[];
  breaking?: boolean;
  grouped?: number;
  source_url?: string;
  source_title?: string;
  source_summary?: string;
  editorial_review_required?: boolean;
  editorial_review_reason?: string;
  conflicting_reports?: { id: string; source: string; title: string; url?: string; timestamp?: string; shared_terms?: string[] }[];
  author?: string;
  platform?: string;
  verification_status?: string;
  related_coverage?: { id: string; source: string; title: string; url: string; timestamp?: string; development_type?: string }[];
  coverage_count?: number;
  editorial_rewrite_status?: string;
  importance_breakdown?: Record<string, number>;
  topics?: string[];
  source_role?: string;
  source_status?: string;
  publisher?: string;
  additional_reporting_count?: number;
  analysis_version?: string;
  story_status?: string;
  event_evolution?: { id?: string; source?: string; title: string; url?: string; timestamp?: string; development_type?: string }[];
  why_it_matters?: string;
  what_to_watch?: string;
  analysis_disclaimer?: string;
  analysis_is_conditional?: boolean;
  editorial_topics?: string[];
  market_exposure?: { market: string; relationship: string; direction: string; reason: string }[];
  market_relevance?: { market: string; status: string }[];
  currency_pairs?: { pair: string; relationship: string; direction: string; confidence: string; reason: string }[];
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
