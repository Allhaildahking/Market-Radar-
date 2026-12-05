"use client";

import { useEffect, type Dispatch, type SetStateAction } from "react";
import { stableStoryId, type Story } from "./terminal-types";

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
  const base=process.env.NEXT_PUBLIC_MARKET_RADAR_API_URL;
  if(!base){setConnection("DEMO MODE");return;}
  let alive=true;
  const mapScore=(x:any)=>{const levelScore=(({CRITICAL:98,HIGH:88,MEDIUM:70,LOW:45} as Record<string,number>)[String(x.level)]??Math.min(100,Math.max(0,Number(x.score||50)*25)));return levelScore;};
  const measureEvent=(raw:any)=>{if(raw?._radar_emitted_at){const ms=Math.max(0,Date.now()-Number(raw._radar_emitted_at)*1000);if(alive)setDeliveryMs(ms);}return raw;};
  const mapStory=(x:any):Story=>{
   const historical=Boolean(x.is_historical||x.historical_seed||x.stale_archive);
   const timestamp=historical?(x.source_timestamp||x.published||undefined):(x.source_timestamp||x.published||x.detected||Date.now());
   return {id:stableStoryId(String(x.id||x.link||Date.now())),time:historical?"ARCHIVE":new Date(timestamp||Date.now()).toLocaleTimeString("en-GB",{timeZone:browserTimeZone}),timestamp,isHistorical:historical,source:x.source||"RSS",category:x.category||"Finance",score:mapScore(x),headline:x.title||"Untitled headline",summary:x.summary||"",tickers:x.assets||[],breaking:x.level==="CRITICAL",source_url:x.source_url||x.link,author:x.author||x.source_author,platform:x.platform,verification_status:x.verification_status,related_coverage:x.related_coverage||[],coverage_count:x.coverage_count||0,importance_breakdown:x.importance_breakdown,topics:x.topics,release_metrics:x.release_metrics};
  };
  fetch(base+"/api/news?limit=200").then(r=>r.json()).then(data=>{if(alive&&Array.isArray(data.items))setLiveStories(data.items.map(mapStory));}).catch(()=>{});
  fetch(base+"/api/market-state",{cache:"no-store"}).then(r=>r.json()).then(data=>{if(alive){if(Array.isArray(data.calendar))setLiveCalendar(data.calendar);if(Array.isArray(data.liquidations))setLiveLiquidations(data.liquidations);if(data.liquidation_summary)setLiquidationSummary(data.liquidation_summary);if(data.tickers)setLivePrices(data.tickers);}}).catch(()=>{});
  fetch(base+"/api/calendar",{cache:"no-store"}).then(r=>r.json()).then(data=>{if(alive&&Array.isArray(data.events))setLiveCalendar(data.events);}).catch(()=>{});
  const loadSourceHealth=()=>fetch(base+"/api/sources",{cache:"no-store"}).then(r=>r.json()).then(data=>{if(alive){setSourceHealth(data);setXStatus(data.x||null);}}).catch(()=>{});
  loadSourceHealth(); const sourceHealthTimer=window.setInterval(loadSourceHealth,30000);
  const refreshSnapshots=()=>{
   fetch(base+"/api/news?limit=200",{cache:"no-store"}).then(r=>r.json()).then(data=>{if(alive&&Array.isArray(data.items))setLiveStories(data.items.map(mapStory));}).catch(()=>{});
   fetch(base+"/api/market-state",{cache:"no-store"}).then(r=>r.json()).then(data=>{if(alive){if(Array.isArray(data.calendar))setLiveCalendar(data.calendar);if(Array.isArray(data.liquidations))setLiveLiquidations(data.liquidations);if(data.liquidation_summary)setLiquidationSummary(data.liquidation_summary);if(data.tickers)setLivePrices(data.tickers);}}).catch(()=>{});
   fetch(base+"/api/calendar",{cache:"no-store"}).then(r=>r.json()).then(data=>{if(alive&&Array.isArray(data.events))setLiveCalendar(data.events);}).catch(()=>{});
  };
  const es=new EventSource(base+"/api/stream");
  es.addEventListener("replay_gap",()=>{if(alive)refreshSnapshots();});
  es.onopen=()=>{if(alive){setConnection("LIVE");refreshSnapshots();}};
  es.onerror=()=>{if(alive)setConnection("RECONNECTING");};
  es.addEventListener("heartbeat",(event:any)=>{try{measureEvent(JSON.parse(event.data));}catch{}});
  es.addEventListener("news",(event:any)=>{try{const item=mapStory(measureEvent(JSON.parse(event.data)));if(alive)setLiveStories(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,200));}catch{}});
  es.addEventListener("story_update",(event:any)=>{try{const item=mapStory(JSON.parse(event.data));if(alive)setLiveStories(v=>v.map(x=>x.id===item.id?item:x));}catch{}});
  es.addEventListener("calendar",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive)setLiveCalendar(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,100));}catch{}});
  es.addEventListener("liquidation",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive)setLiveLiquidations(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,100));}catch{}}); es.addEventListener("ticker",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive)setLivePrices(v=>({...v,[item.symbol]:item}));}catch{}}); es.addEventListener("liquidation_summary",(event:any)=>{try{const item=measureEvent(JSON.parse(event.data));if(alive)setLiquidationSummary(item);}catch{}});
  return ()=>{alive=false;window.clearInterval(sourceHealthTimer);es.close();};
 },[browserTimeZone]);
}
