"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Activity, ArrowDownRight, ArrowUpRight, Bell, Bookmark, CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Clock3, Copy, ExternalLink, Filter, Globe2, LayoutGrid, Menu, Moon, MoreHorizontal, Plus, Radio, Search, Settings, Share2, Shield, SlidersHorizontal, Star, Sun, X, Zap } from "lucide-react";

type Story = { id:number; time:string; source:string; category:string; score:number; headline:string; summary:string; tickers:string[]; breaking?:boolean; grouped?:number; };
const stories:Story[] = [
 {id:1,time:"13:21:08",source:"FED GURU",category:"Finance",score:98,headline:"Federal Reserve officials signal policy patience as markets reassess the 2027 rate path",summary:"A roundup of public remarks and policy commentary. This is illustrative interface content, not a live verified report.",tickers:["DXY","US10Y","BTC"],breaking:true,grouped:12},
 {id:2,time:"13:18:42",source:"SEC",category:"Crypto",score:94,headline:"SEC publishes new digital-asset custody guidance for registered investment advisers",summary:"Official-source style example showing how regulatory developments will be grouped and attributed.",tickers:["BTC","COIN","ETH"],grouped:5},
 {id:3,time:"13:14:19",source:"BLS GURU",category:"Finance",score:91,headline:"US labor-market data puts the next inflation reading back in focus",summary:"Macro context and source links will be attached when the collector ingests a verified publication.",tickers:["DXY","GOLD","US500"],grouped:8},
 {id:4,time:"13:09:55",source:"X @MARKETWIRE",category:"Stocks",score:86,headline:"Nvidia supplier commentary draws fresh attention to data-centre demand into 2027",summary:"Social posts will be shown with the original author, timestamp and direct post link. No fabricated attribution.",tickers:["NVDA","SMH"]},
 {id:5,time:"12:58:31",source:"TREASURY",category:"Politics",score:79,headline:"US Treasury updates its borrowing estimates ahead of the next quarterly refunding",summary:"Official Treasury publications are prioritised over reposts and commentary.",tickers:["US10Y","DXY"],grouped:3},
 {id:6,time:"12:46:02",source:"COINDESK",category:"Crypto",score:74,headline:"Bitcoin holds a narrow range as traders wait for the next macro catalyst",summary:"Market context will be paired with independent price data when a permitted feed is connected.",tickers:["BTC","ETH"]},
 {id:7,time:"12:31:47",source:"ECB",category:"Finance",score:68,headline:"European Central Bank account highlights a cautious debate over the inflation outlook",summary:"Primary-source item from a central bank publication.",tickers:["EURUSD","DXY"]},
 {id:8,time:"12:12:16",source:"TECH BRIEF",category:"Tech",score:62,headline:"Major cloud providers outline new infrastructure spending priorities",summary:"Technology developments can be linked to affected public-market assets.",tickers:["MSFT","AMZN","NVDA"]},
];
const events = [
 {time:"14:30",flag:"🇺🇸",region:"ECONOMY · US",name:"Initial Jobless Claims",forecast:"221K",previous:"218K",impact:"HIGH"},
 {time:"16:00",flag:"🇺🇸",region:"ECONOMY · US",name:"ISM Services PMI",forecast:"52.1",previous:"52.4",impact:"MED"},
 {time:"18:00",flag:"🇪🇺",region:"CENTRAL BANKS · EU",name:"ECB President speaks",forecast:"—",previous:"—",impact:"MED"},
 {time:"20:00",flag:"🇺🇸",region:"ECONOMY · US",name:"30-Year Bond Auction",forecast:"—",previous:"4.65%",impact:"LOW"},
];
const categories=["All","Finance","Crypto","Stocks","Politics","Tech"];
const nav=[{group:"TERMINAL",items:[["News Terminal","/","◉"],["Economic Calendar","/economic-calendar","▦"],["Live Releases","/releases","◷"]]},{group:"DATA",items:[["Crypto Liquidations","/liquidations","▥"]]},{group:"TRACKERS",items:[["Bitcoin Halving","/bitcoin-halving","₿"],["US Debt","/us-debt","▤"]]}];

export default function Home(){
 const [liveStories,setLiveStories]=useState<Story[]>([]); const [connection,setConnection]=useState("CONNECTING"); const [category,setCategory]=useState("All"); const [importance,setImportance]=useState(75); const [sort,setSort]=useState("Latest"); const [query,setQuery]=useState(""); const [selected,setSelected]=useState<Story|null>(null); const [showNew,setShowNew]=useState(false); const [feedName,setFeedName]=useState(""); const [feedQuery,setFeedQuery]=useState(""); const [customFeeds,setCustomFeeds]=useState<string[]>([]); const [activeFeed,setActiveFeed]=useState("All news"); const [mobileTab,setMobileTab]=useState("News"); const [theme,setTheme]=useState<"dark"|"light">("dark"); const [bookmarks,setBookmarks]=useState<number[]>([]); const [newItems,setNewItems]=useState(0); const [showCalendar,setShowCalendar]=useState(true);
 const allStories=[...liveStories,...stories.filter(s=>!liveStories.some(x=>x.headline===s.headline))];
 const filtered=useMemo(()=>allStories.filter(s=>(category==="All"||s.category===category)&&s.score>=importance&&(!query||[s.headline,s.source,...s.tickers].join(" ").toLowerCase().includes(query.toLowerCase()))),[category,importance,query,liveStories]);

 useEffect(()=>{
  const base=process.env.NEXT_PUBLIC_MARKET_RADAR_API_URL;
  if(!base){setConnection("DEMO MODE");return;}
  let alive=true;
  const mapStory=(x:any):Story=>({id:Math.abs(String(x.id||x.link||Date.now()).split("").reduce((a:number,c:string)=>a+c.charCodeAt(0),0)),time:new Date(x.detected||Date.now()).toLocaleTimeString("en-GB"),source:x.source||"RSS",category:x.category||"Finance",score:x.score||({CRITICAL:98,HIGH:88,MEDIUM:70,LOW:45}[x.level]||50),headline:x.title||"Untitled headline",summary:x.summary||"",tickers:x.assets||[],breaking:x.level==="CRITICAL"});
  fetch(base+"/api/news?limit=100").then(r=>r.json()).then(data=>{if(alive&&Array.isArray(data.items))setLiveStories(data.items.map(mapStory));}).catch(()=>{});
  const es=new EventSource(base+"/api/stream");
  es.onopen=()=>{if(alive)setConnection("LIVE");};
  es.onerror=()=>{if(alive)setConnection("RECONNECTING");};
  es.addEventListener("news",(event:any)=>{try{const item=mapStory(JSON.parse(event.data));if(alive)setLiveStories(v=>[item,...v.filter(x=>x.id!==item.id)].slice(0,200));}catch{}});
  return ()=>{alive=false;es.close();};
 },[]);
\n const toggleBookmark=(id:number)=>setBookmarks(v=>v.includes(id)?v.filter(x=>x!==id):[...v,id]);
 const createFeed=()=>{if(feedName.trim()&&feedQuery.trim()){setCustomFeeds(v=>[...v,feedName.trim()]);setActiveFeed(feedName.trim());setShowNew(false);setFeedName("");setFeedQuery("");}};
 return <main className={theme==="light"?"app light":"app"}>
  <aside className="sidebar">
   <div className="brand"><div className="brand-mark"><Activity size={19}/></div><div><b>MARKET<span>RADAR</span></b><small>FINANCIAL INTELLIGENCE</small></div></div>
   <div className="nav-scroll">{nav.map(group=><section className="nav-group" key={group.group}><div className="nav-label">{group.group}</div>{group.items.map(([label,href,glyph])=><Link key={label} href={href} className={label==="News Terminal"?"nav-item active":"nav-item"}><span className="nav-glyph">{glyph}</span>{label}{label==="News Terminal"&&<i/>}</Link>)}</section>)}</div>
   <div className="sidebar-bottom"><button className="pro-card"><span className="pro-star"><Star size={15} fill="currentColor"/></span><span><b>Market Radar Pro</b><small>Unlock real-time intelligence</small></span><ChevronRight/></button><button className="nav-item"><Settings size={16}/> Settings</button><div className="legal">Privacy　·　Terms　·　Disclaimer<br/>Contact　·　© 2026 Market Radar</div></div>
  </aside>
  <section className="workspace">
   <header className="topbar"><div className="mobile-brand"><div className="brand-mark"><Activity size={17}/></div> MARKET RADAR</div><div className="crumb"><span>TERMINAL</span><b>/</b> News Terminal</div><div className="top-actions"><span className="connection"><i/> {connection}</span><button className="icon-btn" aria-label="Notifications"><Bell size={17}/></button><button className="icon-btn" onClick={()=>setTheme(theme==="dark"?"light":"dark")} aria-label="Toggle theme">{theme==="dark"?<Sun size={17}/>:<Moon size={17}/>}</button><button className="avatar">DG</button></div></header>
   <div className="mobile-tabs"><button className={mobileTab==="News"?"selected":""} onClick={()=>setMobileTab("News")}>News</button><button className={mobileTab==="Calendar"?"selected":""} onClick={()=>setMobileTab("Calendar")}>Calendar</button></div>
   <div className="terminal-grid">
    <section className={"news-column "+(mobileTab==="Calendar"?"mobile-hidden":"")}>
     <div className="page-heading"><div><div className="eyebrow">MARKET INTELLIGENCE / LIVE WIRE</div><h1>News Terminal</h1><p>Market-moving headlines, grouped and ranked by impact.</p></div><div className="heading-tools"><button className="subtle-btn"><Bell size={15}/> Alerts</button><button className="subtle-btn"><SlidersHorizontal size={15}/> Layout</button></div></div>
     <div className="search-wrap"><Search size={17}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search the news, companies or tickers..."/><kbd>⌘ K</kbd></div>
     <div className="feed-tabs"><button className={activeFeed==="All news"?"feed-tab active-tab": "feed-tab"} onClick={()=>setActiveFeed("All news")}>All news</button>{customFeeds.map(f=><button key={f} className={activeFeed===f?"feed-tab active-tab":"feed-tab"} onClick={()=>setActiveFeed(f)}>{f}</button>)}<button className="add-feed" onClick={()=>setShowNew(true)}><Plus size={15}/> New feed</button><span className="feed-spacer"/><button className="scope-btn">All news <ChevronDown size={13}/></button></div>
     <div className="category-row">{categories.map(c=><button key={c} onClick={()=>setCategory(c)} className={category===c?"category-chip chosen":"category-chip"}>{c}</button>)}</div>
     <div className="controls-row"><div className="importance"><span>IMPORTANCE</span><input aria-label="Minimum news importance" type="range" min="0" max="100" value={importance} onChange={e=>setImportance(Number(e.target.value))}/><b>{importance}%</b></div><div className="sort-switch"><button className={sort==="Latest"?"on":""} onClick={()=>setSort("Latest")}>Latest</button><button className={sort==="Top"?"on":""} onClick={()=>setSort("Top")}>Top</button></div></div>
     <div className="stream-head"><span><i className="live-dot"/> HEADLINE STREAM</span><span>{filtered.length} STORIES <span className="muted">· SAMPLE DATA</span></span></div>
     {newItems>0&&<button className="new-items" onClick={()=>setNewItems(0)}>{newItems} new items <ArrowUpRight size={14}/></button>}
     <div className="story-list">{[...filtered].sort((a,b)=>sort==="Top"?b.score-a.score:0).map(s=><article className="story" key={s.id} onClick={()=>setSelected(s)}><div className={s.score>=90?"impact high":s.score>=75?"impact medium":"impact low"}/><div className="story-body"><div className="story-meta"><time>{s.time}</time><span className="source">{s.source}</span><span className="category-tag">{s.category.toUpperCase()}</span>{s.grouped&&<span className="group-count">+{s.grouped}</span>}<span className="score">IMPACT {s.score}</span></div>{s.breaking&&<span className="breaking">JUST IN</span>}<h2>{s.headline}</h2><p>{s.summary}</p><div className="story-foot"><div className="ticker-list">{s.tickers.map(t=><span key={t} className="ticker">{t}</span>)}</div><div className="story-actions"><button aria-label="Bookmark" onClick={e=>{e.stopPropagation();toggleBookmark(s.id)}} className={bookmarks.includes(s.id)?"saved":""}><Bookmark size={15} fill={bookmarks.includes(s.id)?"currentColor":"none"}/></button><button aria-label="Share" onClick={e=>e.stopPropagation()}><Share2 size={15}/></button><button aria-label="Open details"><ExternalLink size={15}/></button></div></div></div></article>)}</div>
     <div className="end-stream">YOU'RE ALL CAUGHT UP <span/> Market Radar sample interface</div>
    </section>
    <aside className={"calendar-column "+(mobileTab==="News"?"mobile-hidden":"")}>
     <div className="panel-heading"><div><div className="eyebrow">MACRO EVENTS</div><h2>Economic Calendar</h2></div><button className="text-link">Full calendar <ExternalLink size={13}/></button></div>
     <div className="calendar-date"><button><ChevronLeft size={15}/></button><b>Today · Thu, Dec 3</b><button><ChevronRight size={15}/></button><button className="today-btn">Today</button></div>
     <div className="calendar-filter"><span>IMPORTANCE</span><input type="range" min="0" max="100" defaultValue="60"/><b>60%</b></div>
     <div className="calendar-cats"><span className="active">ALL</span><span>ECONOMY</span><span>CENTRAL BANKS</span><span>STOCKS</span></div>
     <div className="next-event"><div><span className="eyebrow">NEXT HIGH-IMPACT EVENT</span><b>Initial Jobless Claims</b><small>United States · Today, 14:30</small></div><div className="countdown">01:08:42</div></div>
     <div className="event-day">TODAY · THURSDAY, DECEMBER 3</div>
     {events.map((e,i)=><div className="event-row" key={e.name}><div className="event-time">{e.time}</div><div className="event-main"><div className="event-region">{e.flag} {e.region}</div><b>{e.name}</b><div className="event-values"><span>FCST <strong>{e.forecast}</strong></span><span>PREV <strong>{e.previous}</strong></span></div></div><span className={"impact-label "+e.impact.toLowerCase()}>{e.impact}</span></div>)}
     <div className="event-day">TOMORROW · FRIDAY, DECEMBER 4</div><div className="empty-event">More scheduled events will appear here when a calendar source is connected.</div>
     <div className="calendar-footer"><button><Globe2 size={14}/> Africa/Lagos <ChevronDown size={12}/></button><button><Filter size={14}/> Filters</button></div>
     <div className="calendar-note"><Shield size={13}/> Calendar values are illustrative placeholders, not verified economic data.</div>
    </aside>
   </div>
  </section>
  {selected&&<div className="drawer-backdrop" onClick={()=>setSelected(null)}><aside className="detail-drawer" onClick={e=>e.stopPropagation()}><div className="drawer-top"><span className="eyebrow">STORY INTELLIGENCE</span><button className="icon-btn" onClick={()=>setSelected(null)}><X size={18}/></button></div><div className="drawer-meta"><span className="category-tag">{selected.category.toUpperCase()}</span><span>{selected.time}</span><span className="score">IMPACT {selected.score}</span></div><h2>{selected.headline}</h2><p className="drawer-summary">{selected.summary}</p><h3>AFFECTED MARKETS</h3><div className="ticker-list">{selected.tickers.map(t=><span className="ticker" key={t}>{t}</span>)}</div><h3>SOURCE</h3><div className="source-card"><b>{selected.source}</b><span>Original source link will be attached by the ingestion pipeline.</span></div><h3>IMPORTANCE & IMPACT</h3><div className="impact-meter"><div><span>Overall importance</span><b>{selected.score}/100</b></div><div className="meter"><i style={{width:selected.score+"%"}}/></div><small>Editorial / deterministic score · sample record</small></div><button className="primary-wide" onClick={()=>toggleBookmark(selected.id)}><Bookmark size={15}/> {bookmarks.includes(selected.id)?"Remove bookmark":"Save story"}</button></aside></div>}
  {showNew&&<div className="modal-backdrop" onClick={()=>setShowNew(false)}><div className="feed-modal" onClick={e=>e.stopPropagation()}><div className="modal-head"><div><span className="eyebrow">PERSONALISE YOUR TERMINAL</span><h2>Create custom feed</h2></div><button className="icon-btn" onClick={()=>setShowNew(false)}><X size={18}/></button></div><label>FEED NAME<input value={feedName} onChange={e=>setFeedName(e.target.value)} placeholder="e.g. Nvidia Drama"/></label><label>BOOLEAN QUERY<textarea value={feedQuery} onChange={e=>setFeedQuery(e.target.value)} placeholder={'(NVIDIA OR "JENSEN HUANG") AND (CHINA OR AI OR CHIPS)'} rows={4}/></label><div className="query-hint"><Check size={14}/> Query builder preview. Matching and validation will activate with the search backend.</div><div className="modal-tags"><span>TOPICS</span>{["AI","Semiconductors","Regulation","Earnings","Bitcoin"].map(t=><button key={t} onClick={()=>setFeedQuery(v=>v?v+" OR "+t.toLowerCase():t.toLowerCase())}>+ {t}</button>)}</div><div className="modal-actions"><button className="subtle-btn" onClick={()=>setShowNew(false)}>Cancel</button><button className="primary-btn" disabled={!feedName.trim()||!feedQuery.trim()} onClick={createFeed}>Create feed <ArrowUpRight size={15}/></button></div></div></div>}
 </main>;
}
