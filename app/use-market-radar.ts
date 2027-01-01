"use client";

import { useEffect, type Dispatch, type SetStateAction } from "react";
import { stableStoryId, type Story } from "./terminal-types";

async function fetchJson(url: string) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error("Market Radar API returned HTTP " + response.status);
  return response.json();
}


type HookArgs = {
  browserTimeZone: string;
  setConnection: Dispatch<SetStateAction<string>>;
  setDeliveryMs: Dispatch<SetStateAction<number | null>>;
  setLiveStories: Dispatch<SetStateAction<Story[]>>;
  setLiveCalendar: Dispatch<SetStateAction<any[]>>;
  setLiveLiquidations: Dispatch<SetStateAction<any[]>>;
  setLivePrices: Dispatch<SetStateAction<Record<string, any>>>;
  setLiquidationSummary: Dispatch<SetStateAction<any>>;
  setXStatus: Dispatch<SetStateAction<any>>;
  setSourceHealth: Dispatch<SetStateAction<any>>;
};

export function useMarketRadar({
  browserTimeZone,
  setConnection,
  setDeliveryMs,
  setLiveStories,
  setLiveCalendar,
  setLiveLiquidations,
  setLivePrices,
  setLiquidationSummary,
  setXStatus,
  setSourceHealth,
}: HookArgs) {
  useEffect(()=>{
  let alive=true;
  const loadGoldQuote=async()=>{
   try{
    const response=await fetch("https://biquote.io/api/XAUUSD",{cache:"no-store"});
    if(!response.ok)throw new Error("biquote HTTP "+response.status);
    const quote=await response.json();
    const quoteTimestamp=Date.parse(quote.timestamp||quote.lastQuoteAt||"");
    const reportedAge=Number(quote.quoteAgeSeconds);
    const ageSeconds=Number.isFinite(reportedAge)?Math.max(0,reportedAge):Number.isFinite(quoteTimestamp)?Math.max(0,Math.floor((Date.now()-quoteTimestamp)/1000)):null;
    const price=Number(quote.mid??((Number(quote.bid)+Number(quote.ask))/2));
    if(!Number.isFinite(price)||price<=0)throw new Error("biquote returned no valid XAUUSD price");
    const marketState=String(quote.marketState||"unknown").toLowerCase();
    const stale=Boolean(quote.stale)||marketState==="closed"||(ageSeconds!==null&&ageSeconds>300);
    const status=stale?"stale":ageSeconds===null?"unverified":"live";
    if(alive)setLivePrices(previous=>({...previous,XAUUSD:{symbol:"XAUUSD",price,bid:Number(quote.bid),ask:Number(quote.ask),change_pct:status==="live"?Number(quote.dayDiffPercent):null,timestamp:quote.timestamp||quote.lastQuoteAt||null,stale,quoteAgeSeconds:ageSeconds,quoteReceivedAt:Date.now(),marketState,source:quote.source||"biquote",status}}));
   }catch(error){
    if(alive)setLivePrices(previous=>previous.XAUUSD?({...previous,XAUUSD:{...previous.XAUUSD,status:"stale",lastError:String(error)}}):({...previous,XAUUSD:{symbol:"XAUUSD",status:"unavailable",source:"biquote"}}));
   }
  };
  void loadGoldQuote();
  const goldQuoteTimer=window.setInterval(()=>{void loadGoldQuote();},30000);
  const base=process.env.NEXT_PUBLIC_MARKET_RADAR_API_URL;
  if(!base){setConnection("DEMO MODE");return ()=>{alive=false;window.clearInterval(goldQuoteTimer);};}
  const mapScore=(x:any)=>{if(x.scoring_model==="weighted_v2"&&Number.isFinite(Number(x.score)))return Math.max(0,Math.min(100,Number(x.score)));return ({CRITICAL:95,HIGH:80,MEDIUM:55,LOW:30} as Record<string,number>)[String(x.level)]??50;};
  const isValidCalendarEvent=(event:any)=>{
   const title=String(event?.title||"").trim();
   if(!title||!event?.starts_at||title.length>220||title.includes("@"))return false;
   if(String(event?.source||"").toLowerCase()!=="statistics canada")return true;
   const lower=title.toLowerCase();
   return title.length<=120&&!/[.!?]/.test(title)&&!/^\d{1,2},\s*\d{4}$/.test(title)&&
    !["[email protected]","email protected","this list is compiled","planning purposes","releases are published","each working day","media relations","date modified","upcoming releases","produced by statistics canada","for more information","may also be updated"].some(token=>lower.includes(token));
  };
  const mapTicker=(raw:any)=>{
   const value=raw?.timestamp??raw?.updated_at??raw?.received_at;
   const numeric=typeof value==="number"?value:Number(value);
   const timestampMs=Number.isFinite(numeric)?(numeric>1e12?numeric:numeric*1000):Date.parse(String(value||""));
   const age=Number.isFinite(timestampMs)?Math.max(0,Math.floor((Date.now()-timestampMs)/1000)):null;
   const maxAge = ["USD_PROXY","US10Y","SPY","QQQ","GOLD_ETF"].includes(String(raw?.symbol)) ? 1800 : 30;
   const status = raw?.status === "closed" ? "closed" : age===null?"unverified":age>maxAge?"stale":"live";
   return {...raw,quoteAgeSeconds:age,quoteReceivedAt:Date.now(),status};
  };
  const measureEvent=(raw:any)=>{if(raw?._radar_emitted_at){const ms=Math.max(0,Date.now()-Number(raw._radar_emitted_at)*1000);if(alive)setDeliveryMs(ms);}return raw;};
  const mapStory=(x:any):Story=>{
   const historical=Boolean(x.is_historical||x.historical_seed||x.stale_archive);
   // Always display the publisher timestamp; detection time is internal metadata, not publication time.
   const timestamp=x.source_timestamp||x.published||undefined;
   const parsedTimestamp=timestamp?new Date(timestamp):null;
   const validTimestamp=parsedTimestamp&&Number.isFinite(parsedTimestamp.getTime());
   const time=validTimestamp?parsedTimestamp.toLocaleString("en-GB",{timeZone:browserTimeZone,dateStyle:"medium",timeStyle:"short"}):"DATE UNAVAILABLE";
   return {id:stableStoryId(String(x.id||x.link||Date.now())),time,timestamp:validTimestamp?timestamp:undefined,isHistorical:historical,source:x.source||"Market Radar",category:x.category||"Finance",score:mapScore(x),headline:x.title||"Untitled headline",summary:x.summary||"",tickers:x.assets||[],breaking:x.level==="CRITICAL",source_url:x.source_url||x.link,author:x.author||x.source_author,platform:x.platform,verification_status:x.verification_status,related_coverage:x.related_coverage||[],coverage_count:x.coverage_count||0,conflicting_reports:x.conflicting_reports||[],editorial_review_required:Boolean(x.editorial_review_required),editorial_review_reason:x.editorial_review_reason,importance_breakdown:x.importance_breakdown,topics:x.topics,release_metrics:x.release_metrics,source_role:x.source_role,source_status:x.source_status,publisher:x.publisher,additional_reporting_count:x.additional_reporting_count,analysis_version:x.analysis_version,story_status:x.story_status,event_evolution:x.event_evolution,why_it_matters:x.why_it_matters,what_to_watch:x.what_to_watch,analysis_disclaimer:x.analysis_disclaimer,analysis_is_conditional:x.analysis_is_conditional,editorial_topics:x.editorial_topics,market_exposure:x.market_exposure,currency_pairs:x.currency_pairs,market_relevance:x.market_relevance};
  };
  fetchJson(base+"/api/news?limit=200").then(data=>{if(alive&&Array.isArray(data.items))setLiveStories(data.items.map(mapStory));}).catch(()=>{});
  fetchJson(base+"/api/market-state").then(data=>{if(alive){if(Array.isArray(data.calendar))setLiveCalendar(data.calendar.filter(isValidCalendarEvent));if(Array.isArray(data.liquidations))setLiveLiquidations(data.liquidations);if(data.liquidation_summary)setLiquidationSummary(data.liquidation_summary);if(data.tickers)setLivePrices(previous=>({...previous,...Object.fromEntries(Object.entries(data.tickers).map(([symbol,quote])=>[symbol,mapTicker(quote)]))}));}}).catch(()=>{});
  fetchJson(base+"/api/calendar").then(data=>{if(alive&&Array.isArray(data.events))setLiveCalendar(data.events.filter(isValidCalendarEvent));}).catch(()=>{});
  const loadSourceHealth=()=>fetchJson(base+"/api/sources").then(data=>{if(alive){setSourceHealth(data);setXStatus(data.bluesky||null);}}).catch(()=>{});
  loadSourceHealth(); const sourceHealthTimer=window.setInterval(loadSourceHealth,30000);
  const refreshSnapshots=()=>{
   fetchJson(base+"/api/news?limit=200").then(data=>{if(alive&&Array.isArray(data.items))setLiveStories(data.items.map(mapStory));}).catch(()=>{});
   fetchJson(base+"/api/market-state").then(data=>{if(alive){if(Array.isArray(data.calendar))setLiveCalendar(data.calendar.filter(isValidCalendarEvent));if(Array.isArray(data.liquidations))setLiveLiquidations(data.liquidations);if(data.liquidation_summary)setLiquidationSummary(data.liquidation_summary);if(data.tickers)setLivePrices(previous=>({...previous,...Object.fromEntries(Object.entries(data.tickers).map(([symbol,quote])=>[symbol,mapTicker(quote)]))}));}}).catch(()=>{});
   fetchJson(base+"/api/calendar").then(data=>{if(alive&&Array.isArray(data.events))setLiveCalendar(data.events.filter(isValidCalendarEvent));}).catch(()=>{});
  };
  const es=new EventSource(base+"/api/stream");
  es.addEventListener("replay_gap",()=>{if(alive)refreshSnapshots();});
  es.onopen=()=>{if(alive){setConnection("LIVE");refreshSnapshots();}};
  es.onerror=()=>{if(alive)setConnection("RECONNECTING");};
  es.addEventListener("heartbeat",(event:any)=>{try{measureEvent(JSON.parse(event.data));}catch{}});
  es.addEventListener("news",(event:any)=>{try{const item=mapStory(measureEvent(JSON.parse(event.data)));if(alive)setLiveStories(v=>[item,...v.filter(x=>x.id!==item.id)].sort((a,b)=>(Date.parse(String(b.timestamp||""))||0)-(Date.parse(String(a.timestamp||""))||0)).slice(0,200));}catch{}});
  es.addEventListener("story_update",(event:any)=>{try{const item=mapStory(JSON.parse(event.data));if(alive)setLiveStories(v=>v.map(x=>x.id===item.id?item:x));}catch{}});
  es.addEventListener("calendar",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive&&isValidCalendarEvent(item))setLiveCalendar(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,100));}catch{}});
  es.addEventListener("liquidation",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive)setLiveLiquidations(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,100));}catch{}}); es.addEventListener("ticker",(event:any)=>{try{const item=mapTicker(measureEvent(JSON.parse(event.data)));if(alive)setLivePrices(v=>({...v,[item.symbol]:item}));}catch{}}); es.addEventListener("liquidation_summary",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive)setLiquidationSummary(item);}catch{}});
  return ()=>{alive=false;window.clearInterval(goldQuoteTimer);window.clearInterval(sourceHealthTimer);es.close();};
 },[browserTimeZone]);
}
