"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Activity, ArrowLeft, ChevronRight, Menu, Settings, X, ExternalLink } from "lucide-react";
import { TIME_ZONE_OPTIONS, TIME_ZONE_STORAGE_KEY, resolveTimeZone, dateKeyInTimeZone, formatInTimeZone } from "../timezone";

type Section = "economic-calendar" | "releases" | "liquidations" | "bitcoin-halving" | "us-debt";
const nav = [
  { group: "NEWS & ECONOMY", items: [["Market News", "/"], ["Economic Calendar", "/economic-calendar"], ["Economic Releases", "/releases"]] },
  { group: "MARKETS", items: [["Liquidations", "/liquidations"]] },
  { group: "TRACKERS", items: [["Bitcoin Supply", "/bitcoin-halving"], ["U.S. Debt", "/us-debt"]] },
] as const;
const titles: Record<Section, string> = {
  "economic-calendar": "Economic Calendar", releases: "Economic Releases",
  liquidations: "Liquidations", "bitcoin-halving": "Bitcoin Supply", "us-debt": "U.S. Debt",
};
const descriptions: Record<Section, string> = {
  "economic-calendar": "Upcoming economic releases and central-bank decisions, with reported results shown when available.",
  releases: "Statements, decisions and economic reports from public institutions.",
  liquidations: "Recent forced liquidations observed across supported crypto derivatives markets. Coverage is not a complete market-wide total.",
  "bitcoin-halving": "Bitcoin issuance, block height and progress towards the next supply reduction.",
  "us-debt": "The latest published U.S. Treasury figures for federal debt outstanding.",
};
const API = process.env.NEXT_PUBLIC_MARKET_RADAR_API_URL || "";
const fmtUsd = (v: unknown) => typeof v === "number" ? "$" + v.toLocaleString("en-US", { maximumFractionDigits: 0 }) : "—";


export default function DataSection({ section: rawSection }: { section: string }) {
  const section = rawSection as Section;
  const valid = Object.prototype.hasOwnProperty.call(titles, section);
  const [menu, setMenu] = useState(false);

  const [timeZoneChoice, setTimeZoneChoice] = useState<string>("local");
  const [releaseReports, setReleaseReports] = useState<any[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [stories, setStories] = useState<any[]>([]);
  const [tape, setTape] = useState<any[]>([]);
  const [summary, setSummary] = useState<any>(null);
  const [prices, setPrices] = useState<Record<string, any>>({});
  const [height, setHeight] = useState<number | null>(null);
  const [debt, setDebt] = useState<any>(null);
  const [debtError, setDebtError] = useState("");
  const [chainError, setChainError] = useState("");
  const [connection, setConnection] = useState("CONNECTING");
  const [clockNow, setClockNow] = useState(Date.now());
  const [selectedEvent, setSelectedEvent] = useState<any>(null);
  const [goldQuote, setGoldQuote] = useState<any>(null);


  useEffect(() => {
    const timer = window.setInterval(() => setClockNow(Date.now()), 5000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const zone = window.localStorage.getItem(TIME_ZONE_STORAGE_KEY);
    if (zone && zone !== "Africa/Lagos" && TIME_ZONE_OPTIONS.some(option => option.value === zone)) setTimeZoneChoice(zone as any);
    else if (zone === "Africa/Lagos") window.localStorage.removeItem(TIME_ZONE_STORAGE_KEY);
  }, []);
  const displayTimeZone = resolveTimeZone(timeZoneChoice);
  const date = (value: string) => formatInTimeZone(value, displayTimeZone, { dateStyle: "medium", timeStyle: "short" });

  useEffect(() => {
    if (section !== "economic-calendar" || events.length === 0) return;
    const eventId = new URLSearchParams(window.location.search).get("event");
    if (!eventId) return;
    const match = events.find(event => String(event.id) === eventId);
    if (match) setSelectedEvent(match);
  }, [events, section]);

  useEffect(() => {
    if (!selectedEvent) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelectedEvent(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [selectedEvent]);

  useEffect(() => {
    if (!valid) return;
    let alive = true;
    if (API) {
      fetch(API + "/api/market-state", { cache: "no-store" }).then(r => r.json()).then(d => {
        if (!alive) return;
        if (Array.isArray(d.calendar)) setEvents(d.calendar);
        if (Array.isArray(d.liquidations)) setTape(d.liquidations);
        if (d.liquidation_summary) setSummary(d.liquidation_summary);
        if (d.tickers) setPrices(d.tickers);
      }).catch(() => {});
      if (section === "economic-calendar") {
        fetch(API + "/api/calendar", { cache: "no-store" }).then(r => r.json()).then(d => { if (alive && Array.isArray(d.events)) setEvents(d.events); }).catch(() => {});
        fetch(API + "/api/news?limit=200", { cache: "no-store" }).then(r => r.json()).then(d => { if (alive && Array.isArray(d.items)) setReleaseReports(d.items.filter((item: any) => item.release_metrics)); }).catch(() => {});
      }
      if (section === "releases") {
        const load = () => fetch(API + "/api/news?limit=200", { cache: "no-store" }).then(r => r.json()).then(d => {
          if (alive && Array.isArray(d.items)) setStories(d.items.filter((x: any) => /federal reserve|sec|cftc|treasury|european central bank|new york fed/i.test(String(x.source || ""))));
        }).catch(() => {});
        load();
      }
      const es = new EventSource(API + "/api/stream");
      es.addEventListener("replay_gap", () => {
        if (!alive) return;
        fetch(API + "/api/market-state", { cache: "no-store" }).then(r => r.json()).then(d => {
          if (!alive) return;
          if (Array.isArray(d.calendar)) setEvents(d.calendar);
          if (Array.isArray(d.liquidations)) setTape(d.liquidations);
          if (d.liquidation_summary) setSummary(d.liquidation_summary);
          if (d.tickers) setPrices(d.tickers);
        }).catch(() => {});
        if (section === "economic-calendar" || section === "releases") {
          fetch(API + "/api/news?limit=200", { cache: "no-store" }).then(r => r.json()).then(d => {
            if (!alive || !Array.isArray(d.items)) return;
            if (section === "economic-calendar") setReleaseReports(d.items.filter((item: any) => item.release_metrics));
            if (section === "releases") setStories(d.items.filter((x: any) => /federal reserve|sec|cftc|treasury|european central bank|new york fed|us bls/i.test(String(x.source || ""))));
          }).catch(() => {});
        }
        if (section === "economic-calendar") {
          fetch(API + "/api/calendar", { cache: "no-store" }).then(r => r.json()).then(d => {
            if (alive && Array.isArray(d.events)) setEvents(d.events);
          }).catch(() => {});
        }
      });
      es.onopen = () => { if (alive) setConnection("CONNECTED"); };
      es.onerror = () => { if (alive) setConnection("RECONNECTING"); };
      es.addEventListener("calendar", (e: any) => { try { const x = JSON.parse(e.data); if (alive) setEvents(v => [x, ...v.filter(y => y.id !== x.id)]); } catch {} });
      es.addEventListener("news", (e: any) => { try { const x = JSON.parse(e.data); if (alive && x.release_metrics) setReleaseReports(v => [x, ...v.filter(y => y.id !== x.id)].slice(0, 200)); if (alive && /federal reserve|sec|cftc|treasury|european central bank|new york fed|us bls/i.test(String(x.source || ""))) setStories(v => [x, ...v.filter(y => y.id !== x.id)].slice(0, 200)); } catch {} });
      es.addEventListener("liquidation", (e: any) => { try { const x = JSON.parse(e.data); if (alive) setTape(v => [x, ...v.filter(y => y.id !== x.id)].slice(0, 100)); } catch {} });
      es.addEventListener("liquidation_summary", (e: any) => { try { if (alive) setSummary(JSON.parse(e.data)); } catch {} });
      es.addEventListener("ticker", (e: any) => { try { const x = JSON.parse(e.data); if (alive) setPrices(v => ({ ...v, [x.symbol]: x })); } catch {} });
      return () => { alive = false; es.close(); };
    }
    setConnection("API NOT CONFIGURED");
    return () => { alive = false; };
  }, [section, valid]);

  useEffect(() => {
    if (section === "bitcoin-halving") {
      fetch("https://mempool.space/api/blocks/tip/height", { cache: "no-store" })
        .then(r => { if (!r.ok) throw new Error("Chain data unavailable"); return r.text(); })
        .then(v => { const n = Number(v); if (!Number.isFinite(n)) throw new Error("Invalid block height"); setHeight(n); })
        .catch(() => setChainError("Bitcoin network data is temporarily unavailable."));
    }
    if (section === "us-debt") {
      const url = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny?sort=-record_date&page%5Bsize%5D=1&fields=record_date,tot_pub_debt_out_amt,debt_held_public_amt,intragov_hold_amt";
      fetch(url, { cache: "no-store" }).then(r => { if (!r.ok) throw new Error("Treasury data unavailable"); return r.json(); })
        .then(d => { if (!d.data?.[0]) throw new Error("No current Treasury record returned"); setDebt(d.data[0]); })
        .catch(() => setDebtError("Treasury data is temporarily unavailable."));
    }
  }, [section]);

  useEffect(() => {
    if (section !== "economic-calendar") return;
    let alive = true;
    const loadGold = async () => {
      try {
        const response = await fetch("https://biquote.io/api/XAUUSD", { cache: "no-store" });
        if (!response.ok) throw new Error("BiQuote HTTP " + response.status);
        const quote = await response.json();
        const price = Number(quote.mid ?? ((Number(quote.bid) + Number(quote.ask)) / 2));
        if (!Number.isFinite(price) || price <= 0) throw new Error("BiQuote returned no valid XAUUSD price");
        const updatedAt = quote.timestamp || quote.lastQuoteAt || null;
        const parsedTimestamp = Date.parse(updatedAt || "");
        const reportedAge = Number(quote.quoteAgeSeconds);
        const age = Number.isFinite(reportedAge)
          ? Math.max(0, reportedAge)
          : Number.isFinite(parsedTimestamp) ? Math.max(0, Math.floor((Date.now() - parsedTimestamp) / 1000)) : null;
        const marketState = String(quote.marketState || "unknown").toLowerCase();
        const stale = Boolean(quote.stale) || marketState === "closed" || (age !== null && age > 300);
        if (alive) setGoldQuote({
          price, updatedAt, quoteAgeSeconds: age, quoteReceivedAt: Date.now(),
          marketState, status: stale ? "stale" : age === null ? "unverified" : "live",
          source: quote.source || "BiQuote",
        });
      } catch {
        if (alive) setGoldQuote((previous: any) => previous ? { ...previous, status: "stale" } : null);
      }
    };
    loadGold();
    const timer = window.setInterval(loadGold, 30000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [section]);

  const todayKey = dateKeyInTimeZone(new Date(), displayTimeZone);
  const goldQuoteAgeBase = Number(goldQuote?.quoteAgeSeconds);
  const goldQuoteAge = goldQuote?.quoteAgeSeconds == null || !Number.isFinite(goldQuoteAgeBase) ? null : Math.max(0, goldQuoteAgeBase + Math.floor((clockNow - Number(goldQuote.quoteReceivedAt || clockNow)) / 1000));
  const goldQuoteAgeLabel = goldQuoteAge == null ? "TIME UNKNOWN" : goldQuoteAge >= 3600 ? Math.floor(goldQuoteAge / 3600) + "h old" : goldQuoteAge >= 60 ? Math.floor(goldQuoteAge / 60) + "m old" : Math.floor(goldQuoteAge) + "s old";
  const goldQuoteStale = goldQuote?.status === "stale" || goldQuoteAge !== null && goldQuoteAge > 300 || goldQuote?.marketState === "closed";
  const visibleCalendarEvents = useMemo(() => events.filter(e => e.starts_at && (Date.parse(e.starts_at) >= Date.now() || dateKeyInTimeZone(e.starts_at, displayTimeZone) === todayKey)).sort((a,b) => Date.parse(a.starts_at)-Date.parse(b.starts_at)), [events, todayKey, displayTimeZone]);
  const halving = 210000;
  const nextHeight = height === null ? null : (Math.floor(height / halving) + 1) * halving;
  const remaining = height === null || nextHeight === null ? null : Math.max(0, nextHeight - height);
  const estimatedDays = remaining === null ? null : Math.round(remaining * 10 / 60 / 24);

  const releaseForEvent = (event: any) => releaseReports.find(item => {
    const title = String(event?.title || "").toLowerCase();
    const indicator = String(item.release_metrics?.indicator || "NFP").toUpperCase();
    const matches = indicator === "NFP" ? title.includes("employment situation") || title.includes("nonfarm payroll")
      : indicator === "CPI" ? title.includes("consumer price") || title.includes("cpi")
      : indicator === "PPI" ? title.includes("producer price") || title.includes("ppi")
      : indicator === "JOLTS" ? title.includes("job openings") || title.includes("jolts") : false;
    const releaseTime = Date.parse(item.published || item.detected || "");
    const eventTime = Date.parse(event?.starts_at || "");
    return matches && Number.isFinite(releaseTime) && Number.isFinite(eventTime) && Math.abs(releaseTime - eventTime) <= 36 * 60 * 60 * 1000;
  });
  const selectedRelease = selectedEvent ? releaseForEvent(selectedEvent) : null;
  const selectedMetrics = selectedEvent?.release_metrics || selectedRelease?.release_metrics;

  if (!valid) return <main className="section-app light"><div className="section-empty"><h1>Page not found</h1><Link href="/">Return to Market News</Link></div></main>;

  return <main className="section-app light">
    <aside className="section-sidebar">
      <Link href="/" className="section-brand"><span><Activity size={18}/></span><b>MARKET<span>RADAR</span><small>FINANCIAL INTELLIGENCE</small></b></Link>
      <nav>{nav.map(group => <section key={group.group}><small>{group.group}</small>{group.items.map(([label, href]) => <Link key={href} href={href} className={href === "/" + section ? "active" : ""}>{label}{href === "/" + section && <i/>}</Link>)}</section>)}</nav>
      <div className="section-sidebar-bottom"><div className="section-mode-label"><Settings size={15}/> Editorial mode <span>Light</span></div><small>Public sources · Source-attributed data</small></div>
    </aside>
    {menu && <div className="section-mobile-backdrop" onClick={() => setMenu(false)}><aside onClick={e => e.stopPropagation()}><div className="section-mobile-head"><b>MARKET RADAR</b><button onClick={() => setMenu(false)}><X size={18}/></button></div>{nav.map(group => <section key={group.group}><small>{group.group}</small>{group.items.map(([label, href]) => <Link key={href} href={href} onClick={() => setMenu(false)}>{label}</Link>)}</section>)}<div className="section-mobile-theme"><Settings size={15}/> Editorial mode · Light</div></aside></div>}
    <section className="section-workspace">
      <header className="section-topbar"><button className="section-menu-btn" onClick={() => setMenu(true)}><Menu size={18}/></button><div><Link href="/">TERMINAL</Link><span> / </span>{titles[section]}</div><span className={"section-connection "+(connection==="CONNECTED"?"is-live":connection==="RECONNECTING"?"is-reconnecting":"is-waiting")}>{connection==="CONNECTED"?"STREAM LIVE":connection==="RECONNECTING"?"STREAM RECONNECTING":connection==="API NOT CONFIGURED"?"API NOT CONFIGURED":"CONNECTING"}</span></header>
      <div className="section-content"><Link href="/" className="section-back"><ArrowLeft size={14}/> Back to Market News</Link>
        <div className="section-heading"><div><small>MARKET INTELLIGENCE / DATA DESK</small><h1>{titles[section]}</h1><p>{descriptions[section]}</p></div><div className="section-heading-tools">{section === "economic-calendar" && <label className="section-timezone-control"><small>TIMEZONE</small><select aria-label="Calendar timezone" value={timeZoneChoice} onChange={event => { setTimeZoneChoice(event.target.value); window.localStorage.setItem(TIME_ZONE_STORAGE_KEY, event.target.value); }}>{TIME_ZONE_OPTIONS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>}<span className="section-live-state">{connection==="CONNECTED"?"LIVE":connection==="RECONNECTING"?"UPDATING":"UNAVAILABLE"}</span></div></div>

        {section === "economic-calendar" && <><section className="data-panel"><div className="data-panel-head"><div><small>PRECIOUS METALS · SPOT REFERENCE</small><h2>XAU/USD · Gold</h2></div><span>BiQuote · updates every 30 seconds</span></div><div className="data-metric-grid"><div className="data-metric"><small>GOLD SPOT · USD / TROY OUNCE</small><b>{goldQuote ? "$" + Number(goldQuote.price).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—"}</b><small>{goldQuote ? goldQuoteStale ? (goldQuote.marketState === "closed" ? "CLOSED · " : "STALE · ") + goldQuoteAgeLabel : goldQuoteAge === null ? "TIME UNKNOWN" : "Updated " + (goldQuote.updatedAt ? formatInTimeZone(goldQuote.updatedAt, displayTimeZone, { dateStyle: "medium", timeStyle: "short" }) : goldQuoteAgeLabel) + " · " + goldQuoteAgeLabel : "Gold price temporarily unavailable"}</small></div></div><p className="data-footnote">Indicative spot reference in USD per troy ounce, not a broker execution quote. Check your broker’s XAUUSD price before trading.</p></section><section className="data-panel"><div className="data-panel-head"><div><small>OFFICIAL SCHEDULE</small><h2>{visibleCalendarEvents.length} events today & upcoming</h2></div><span>U.S. and Canadian public institutions</span></div>{visibleCalendarEvents.length ? visibleCalendarEvents.map(e => <article className="data-row calendar-event-row" key={e.id}><div className="data-row-time">{date(e.starts_at)}</div><div><button className="calendar-event-title" type="button" onClick={() => setSelectedEvent(e)}>{e.title}</button><small>{e.country || "US"} · {e.source} · {displayTimeZone}</small><p>{releaseForEvent(e) ? "Verified results available" : "Open schedule and available release data"}{e.data_conflicts?.length ? " · Source values disagree" : ""}{e.market_reactions ? " · Market reaction tracked" : ""}</p><a href={e.source_url} onClick={event => event.stopPropagation()} target="_blank" rel="noreferrer">Official calendar <ExternalLink size={12}/></a></div><em className={"impact-" + String(e.impact || "low").toLowerCase()}>{e.impact || "LOW"}</em></article>) : <div className="data-empty">No verified upcoming events returned by the calendar source. No sample events are shown.</div>}<p className="data-footnote">Calendar dates are official schedules. Release results appear in the event detail view when a verified report is available; consensus forecasts are attributed separately from official results.</p></section>{selectedEvent && <div className="release-modal-backdrop" role="presentation" onClick={() => setSelectedEvent(null)}><section className="release-modal" role="dialog" aria-modal="true" aria-labelledby="release-modal-title" onClick={event => event.stopPropagation()}><div className="release-modal-head"><div><small>ECONOMIC RELEASE / EVENT DETAIL</small><h2 id="release-modal-title">{selectedEvent.title}</h2><p>{date(selectedEvent.starts_at)} · {selectedEvent.country || "US"} · {displayTimeZone}</p></div><button type="button" onClick={() => setSelectedEvent(null)} aria-label="Close release details">×</button></div>{selectedMetrics ? <><div className="release-result-grid">
<div><small>REPORTED · {selectedMetrics.indicator || "NFP"}</small><b>{selectedMetrics.indicator === "CPI" || selectedMetrics.indicator === "PPI" ? (typeof selectedMetrics.actual?.month_over_month_percent === "number" ? selectedMetrics.actual.month_over_month_percent.toFixed(1) + "%" : "Not reported") : selectedMetrics.indicator === "JOLTS" ? (typeof selectedMetrics.actual?.job_openings_millions === "number" ? selectedMetrics.actual.job_openings_millions.toFixed(1) + "M" : "Not reported") : (typeof selectedMetrics.nonfarm_payroll_change === "number" ? (selectedMetrics.nonfarm_payroll_change > 0 ? "+" : "") + selectedMetrics.nonfarm_payroll_change.toLocaleString("en-US") : "Not reported")}</b><em>{selectedMetrics.reference_month || "Latest reported period"}</em></div>
<div><small>FORECAST</small><b>Not supplied</b><em>No estimate available</em></div>
<div><small>PREVIOUS · REVISED</small><b>{selectedMetrics.indicator === "NFP" && selectedMetrics.revisions?.length ? selectedMetrics.revisions[selectedMetrics.revisions.length - 1].revised.toLocaleString("en-US") : (selectedMetrics.indicator === "CPI" || selectedMetrics.indicator === "PPI") && typeof selectedMetrics.previous?.month_over_month_percent === "number" ? selectedMetrics.previous.month_over_month_percent.toFixed(1) + "%" : "Not supplied"}</b><em>{selectedMetrics.indicator === "NFP" && selectedMetrics.revisions?.length ? "Revised prior-period value" : selectedMetrics.previous?.reference_month ? selectedMetrics.previous.reference_month + " · prior month" : "No verified prior value attached"}</em></div>
</div>
<div className="release-result-grid secondary">
{selectedMetrics.indicator === "CPI" || selectedMetrics.indicator === "PPI" ? <div><small>YEAR OVER YEAR</small><b>{typeof selectedMetrics.actual?.year_over_year_percent === "number" ? selectedMetrics.actual.year_over_year_percent.toFixed(1) + "%" : "Not reported"}</b><em>Reported figure</em></div> : selectedMetrics.indicator === "JOLTS" ? <><div><small>HIRES</small><b>{typeof selectedMetrics.actual?.hires_millions === "number" ? selectedMetrics.actual.hires_millions.toFixed(1) + "M" : "Not reported"}</b><em>Reported figure</em></div><div><small>SEPARATIONS</small><b>{typeof selectedMetrics.actual?.separations_millions === "number" ? selectedMetrics.actual.separations_millions.toFixed(1) + "M" : "Not reported"}</b><em>Reported figure</em></div></> : <><div><small>UNEMPLOYMENT RATE</small><b>{typeof selectedMetrics.unemployment_rate_percent === "number" ? selectedMetrics.unemployment_rate_percent.toFixed(1) + "%" : "Not reported"}</b><em>Reported figure</em></div><div><small>AVG. HOURLY EARNINGS</small><b>{typeof selectedMetrics.average_hourly_earnings_usd === "number" ? "$" + selectedMetrics.average_hourly_earnings_usd.toFixed(2) : "Not reported"}</b><em>Reported figure</em></div></>}
</div><div className="release-analysis"><small>WHAT THE RELEASE SAYS</small><p>Reported values are shown above when available. Market estimates are kept separate from published results.</p>{selectedMetrics.indicator === "CPI" || selectedMetrics.indicator === "PPI" ? <p><b>Market context:</b> Inflation readings can shift interest-rate expectations, Treasury yields, the US dollar and gold. Compare the actual with a separately sourced consensus before judging the surprise.</p> : <p><b>Market context:</b> Softer employment and wage growth can weigh on the US dollar and support gold, but the first price reaction can reverse. Check Treasury yields, the dollar and XAU/USD price action before drawing a trading conclusion.</p>}</div>{Array.isArray(selectedEvent.data_conflicts) && selectedEvent.data_conflicts.length > 0 && <div className="release-conflict"><small>DATA INTEGRITY · SOURCE DISAGREEMENT</small><b>{selectedEvent.data_conflicts.length} numeric disagreement(s) detected</b>{selectedEvent.data_conflicts.map((conflict:any,index:number)=><p key={index}>{conflict.field}: {conflict.existing_value} ({conflict.existing_source}) vs {conflict.incoming_value} ({conflict.incoming_source})</p>)}<em>Both source values are retained. Check the original sources before using the figure.</em></div>}{selectedEvent.market_reactions && <div className="release-reactions"><small>OBSERVED CROSS-ASSET PRICE MOVEMENT</small>{Object.entries(selectedEvent.market_reactions).map(([window,reaction]:[string,any])=><div key={window}><b>{window}</b>{Object.entries(reaction.assets||{}).map(([symbol,asset]:[string,any])=><span key={symbol}>{symbol} {Number(asset.change_percent)>=0?"+":""}{Number(asset.change_percent).toFixed(2)}%</span>)}</div>)}<em>Observed price changes around the published release time, not proof of causation. Only assets with usable before/after quotes are shown.</em></div>}<div className="release-sources"><small>DATA SOURCE</small><a href={selectedEvent.release_source_url || selectedMetrics.source_url || selectedRelease?.source_url || selectedEvent.source_url} target="_blank" rel="noreferrer">{selectedMetrics.source || selectedEvent.release_source || selectedEvent.source || "Source data"} · {selectedEvent.release_report_url ? "series data" : "official release"} <ExternalLink size={12}/></a>{selectedEvent.release_report_url && <a href={selectedEvent.release_report_url} target="_blank" rel="noreferrer">Original BLS report <ExternalLink size={12}/></a>}</div></> : <><div className="release-pending"><b>Release data not yet attached</b><p>The schedule is verified, but actual, forecast and previous values aren't available in the calendar feed for this event yet. The event time and source below are the verified schedule details.</p></div><a className="data-source-link" href={selectedEvent.source_url} target="_blank" rel="noreferrer">Open official source <ExternalLink size={13}/></a></>}<div className="release-modal-footer"><span>Schedule source: {selectedEvent.source}</span><button type="button" onClick={() => setSelectedEvent(null)}>Close</button></div></section></div>}</>}

        {section === "releases" && <section className="data-panel"><div className="data-panel-head"><div><small>OFFICIAL INSTITUTION HEADLINES</small><h2>{stories.length} recent source items</h2></div><span>Latest institutional updates</span></div>{stories.length ? stories.map(s => <article className="data-row" key={s.id}><div className="data-row-time">{s.published ? date(s.published) : s.detected ? date(s.detected) : "Time not supplied"}</div><div><b>{s.title}</b><small>{s.source} · {s.publication_status || "Publisher headline"}</small><p>{s.summary || "No summary was supplied by the publisher."}</p><a href={s.source_url || s.link} target="_blank" rel="noreferrer">Open source <ExternalLink size={12}/></a></div></article>) : <div className="data-empty">No recent official-source headlines are currently available in the live news window.</div>}<p className="data-footnote">Statements and reports are linked to their original publishers. Reported figures appear with the relevant release when available.</p></section>}

        {section === "liquidations" && <><div className="data-metric-grid"><div className="data-metric"><small>30-MIN TOTAL · OBSERVED LIQUIDATIONS</small><b>{summary ? fmtUsd(summary.total_usd) : "Waiting for stream…"}</b></div><div className="data-metric"><small>LONG POSITIONS</small><b>{summary ? fmtUsd(summary.long_usd) : "—"}</b></div><div className="data-metric"><small>SHORT POSITIONS</small><b>{summary ? fmtUsd(summary.short_usd) : "—"}</b></div></div><section className="data-panel"><div className="data-panel-head"><div><small>RECENT LIQUIDATIONS</small><h2>{tape.length} recent snapshots</h2></div><span>Crypto derivatives markets</span></div>{tape.length ? tape.map(x => <article className="data-row" key={x.id}><div className="data-row-time">{x.timestamp ? formatInTimeZone(x.timestamp, displayTimeZone, { hour: "2-digit", minute: "2-digit" }) : "—"}</div><div><b>{x.symbol} · {x.side}</b><small>{x.exchange} · Price {x.price} · Qty {x.quantity}</small></div><strong>{fmtUsd(x.notional_usd)}</strong></article>) : <div className="data-empty">No recent liquidation reports. A quiet market is not a zero-liquidation claim.</div>}<p className="data-footnote">Figures reflect reported liquidation activity observed across the covered exchanges. They are not a complete market-wide total.</p></section><section className="data-panel"><div className="data-panel-head"><div><small>LIVE SPOT PRICES</small><h2>Market watch</h2></div><span>Market prices</span></div><div className="data-price-grid">{["BTCUSDT","ETHUSDT","SOLUSDT","BNBUSDT","XRPUSDT"].map(s => { const quote = prices[s]; const rawStamp = Number(quote?.timestamp); const stampMs = Number.isFinite(rawStamp) ? (rawStamp > 1e12 ? rawStamp : rawStamp * 1000) : NaN; const age = Number.isFinite(stampMs) ? Math.max(0, Math.floor((clockNow - stampMs) / 1000)) : null; const fresh = age !== null && age <= 30; const ageLabel = age === null ? "TIME UNKNOWN" : age >= 3600 ? Math.floor(age / 3600) + "h old" : age >= 60 ? Math.floor(age / 60) + "m old" : age + "s old"; return <div key={s}><small>{s.replace("USDT","")}</small><b>{quote ? fmtUsd(Number(quote.price)) : "Connecting…"}</b><em className={fresh ? "price-up" : "price-stale"}>{!quote ? "—" : !fresh ? "STALE · " + ageLabel : (Number(quote.change_pct) >= 0 ? "+" : "") + Number(quote.change_pct).toFixed(2) + "% · " + ageLabel}</em></div>; })}</div><p className="data-footnote">Binance public spot stream. Exchange quote age is shown; these are reference prices, not execution quotes.</p></section></>}

        {section === "bitcoin-halving" && <section className="data-panel"><div className="data-panel-head"><div><small>BITCOIN NETWORK</small><h2>Issuance tracker</h2></div><span>Bitcoin network</span></div><div className="data-metric-grid"><div className="data-metric"><small>CURRENT BLOCK HEIGHT</small><b>{height?.toLocaleString() || "Loading…"}</b></div><div className="data-metric"><small>NEXT HALVING HEIGHT</small><b>{nextHeight?.toLocaleString() || "—"}</b></div><div className="data-metric"><small>BLOCKS REMAINING</small><b>{remaining?.toLocaleString() || "—"}</b></div></div><div className="halving-progress"><div><span>Progress to next halving</span><b>{height !== null && nextHeight !== null ? ((height % halving) / halving * 100).toFixed(2) + "%" : "—"}</b></div><i><span style={{width: height !== null ? ((height % halving) / halving * 100) + "%" : "0%"}}/></i></div><p className="data-footnote">{height !== null ? "Approx. " + estimatedDays + " days remaining at the protocol's 10-minute average block interval. Calendar date is an estimate, not a prediction." : chainError || "Waiting for public chain data."} Reward after the next halving: 1.5625 BTC per block, assuming the current 3.125 BTC subsidy.</p><a className="data-source-link" href="https://mempool.space/" target="_blank" rel="noreferrer">Explore Bitcoin network data <ExternalLink size={13}/></a></section>}

        {section === "us-debt" && <section className="data-panel"><div className="data-panel-head"><div><small>U.S. TREASURY · DEBT TO THE PENNY</small><h2>Federal debt outstanding</h2></div><span>Official Fiscal Data</span></div>{debt ? <><div className="data-metric-grid"><div className="data-metric"><small>TOTAL PUBLIC DEBT OUTSTANDING</small><b>{fmtUsd(Number(debt.tot_pub_debt_out_amt))}</b></div><div className="data-metric"><small>HELD BY THE PUBLIC</small><b>{fmtUsd(Number(debt.debt_held_public_amt))}</b></div><div className="data-metric"><small>INTRAGOVERNMENTAL HOLDINGS</small><b>{fmtUsd(Number(debt.intragov_hold_amt))}</b></div></div><p className="data-footnote">Treasury record date: {debt.record_date}. This is the latest record returned by the official endpoint, not an intraday live counter.</p></> : <div className="data-empty">{debtError || "Loading latest Treasury record…"}</div>}<a className="data-source-link" href="https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/" target="_blank" rel="noreferrer">Open Treasury dataset <ExternalLink size={13}/></a></section>}
      </div>
    </section>
  </main>;
}
