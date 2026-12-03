"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { Activity, ArrowLeft, ArrowUpRight, Database, RadioTower } from "lucide-react";

type LiveEvent = { id:string; title?:string; date_text?:string; source?:string; source_url?:string; impact?:string; symbol?:string; side?:string; exchange?:string; notional_usd?:number; price?:number; quantity?:number; timestamp?:number; };

const modules: Record<string,{title:string;eyebrow:string;description:string;sections:{title:string;body:string}[]}> = {
 "economic-calendar":{title:"Economic Calendar",eyebrow:"MACRO EVENTS",description:"Officially scheduled economic releases, shown as soon as the source schedule is ingested.",sections:[{title:"Live release schedule",body:"Dates and event names are attributed to their official publisher. Actual, forecast and previous values remain blank until the official release supplies them."}]},
 "releases":{title:"Live Releases",eyebrow:"MACRO DATA PRINTS",description:"Monitor official macroeconomic publications and source timestamps.",sections:[{title:"Release monitor",body:"New official release events are displayed with source attribution. No consensus or actual figure is invented."}]},
 "liquidations":{title:"Crypto Liquidations",eyebrow:"DERIVATIVES INTELLIGENCE",description:"Live forced-order events from connected public exchange streams.",sections:[{title:"Liquidation tape",body:"The current adapter is Binance USD-M. Its all-market force-order stream is sampled/aggregated, not a complete liquidation tape."}]},
 "bitcoin-halving":{title:"Bitcoin Halving",eyebrow:"BITCOIN SUPPLY TRACKER",description:"Track Bitcoin's protocol issuance schedule.",sections:[{title:"Network data",body:"Live block-height integration is not yet configured. No countdown is fabricated."}]},
 "us-debt":{title:"US Debt",eyebrow:"SOVEREIGN DEBT TRACKER",description:"Monitor official US federal debt publications.",sections:[{title:"Treasury data",body:"The debt figure will appear with its official reporting date and source when the Treasury adapter is connected."}]}
};

export default function ModulePage(){
 const params=useParams<{module:string}>();
 const module=String(params?.module||"");
 const data=modules[module];
 const [connected,setConnected]=useState(false);
 const [calendar,setCalendar]=useState<LiveEvent[]>([]);
 const [liquidations,setLiquidations]=useState<LiveEvent[]>([]);
 const [sourceStatus,setSourceStatus]=useState("CONNECTING");
 const base=process.env.NEXT_PUBLIC_MARKET_RADAR_API_URL;

 useEffect(()=>{
  if(!base){setSourceStatus("DEMO MODE");return;}
  let alive=true;
  const apply=(packet:any)=>{
   const event=packet?.event;const item=packet?.data as LiveEvent;
   if(!item)return;
   if(event==="calendar")setCalendar(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,250));
   if(event==="liquidation")setLiquidations(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,500));
  };
  fetch(base+"/api/events").then(r=>r.json()).then(data=>{
   if(!alive)return;
   for(const packet of data.events||[])apply(packet);
  }).catch(()=>{});
  const stream=new EventSource(base+"/api/stream");
  stream.onopen=()=>{if(alive){setConnected(true);setSourceStatus("LIVE");}};
  stream.onerror=()=>{if(alive){setConnected(false);setSourceStatus("RECONNECTING");}};
  stream.addEventListener("calendar",(event:any)=>{try{if(alive)apply({event:"calendar",data:JSON.parse(event.data)});}catch{}});
  stream.addEventListener("liquidation",(event:any)=>{try{if(alive)apply({event:"liquidation",data:JSON.parse(event.data)});}catch{}});
  return ()=>{alive=false;stream.close();};
 },[base]);

 const liveRows=useMemo(()=>module==="liquidations"?liquidations:calendar,[module,liquidations,calendar]);
 if(!data)return <main className="module-page"><div className="module-top"><Link href="/">← Back to News Terminal</Link><span>MARKET RADAR</span></div><section className="module-content"><div className="eyebrow">MODULE NOT FOUND</div><h1>That terminal isn't on the map.</h1><p>Choose a module from the navigation.</p><Link className="module-back" href="/">Return to News Terminal</Link></section></main>;

 return <main className="module-page">
  <header className="module-top"><Link href="/"><ArrowLeft size={15}/> News Terminal</Link><span><Activity size={15}/> MARKET RADAR</span></header>
  <section className="module-content">
   <div className="eyebrow">{data.eyebrow} / MARKET RADAR</div>
   <h1>{data.title}</h1><p className="module-description">{data.description}</p>
   <div className="module-status"><span><i/> {sourceStatus}</span><small>{connected?"Receiving live event stream":"Live connector status"}</small></div>
   <div className="module-metrics"><div><Database size={15}/>{module==="liquidations"?liquidations.length:calendar.length} live events received</div><div><RadioTower size={15}/>{connected?"Stream connected":"Waiting for backend"}</div></div>
   {(module==="economic-calendar"||module==="releases"||module==="liquidations")&&<section className="module-sections">
    <article><h2>{module==="liquidations"?"Live liquidation tape":"Official source schedule"}</h2>
     {liveRows.length===0?<p>No live events received yet. The panel will populate when the backend publishes an event.</p>:
      <div className="module-live-list">{liveRows.slice(0,100).map((item,i)=><div key={item.id||i}>
       <b>{module==="liquidations"?item.symbol+" · "+item.side:item.title}</b>
       <p>{module==="liquidations"?item.exchange+" · $"+Number(item.notional_usd||0).toLocaleString()+" · "+(item.price||"—"):(item.source||"Official source")+" · "+(item.date_text||"Schedule entry")}</p>
       {item.source_url&&<a href={item.source_url} target="_blank" rel="noreferrer">Original source ↗</a>}
      </div>)}</div>}
    </article>
   </section>}
   {module!=="economic-calendar"&&module!=="releases"&&module!=="liquidations"&&<div className="module-sections">{data.sections.map(s=><article key={s.title}><h2>{s.title}</h2><p>{s.body}</p></article>)}</div>}
   <Link className="module-back" href="/">Back to News Terminal <ArrowUpRight size={14}/></Link>
  </section><footer>© 2026 Market Radar · Information only, not financial advice</footer>
 </main>;
}
