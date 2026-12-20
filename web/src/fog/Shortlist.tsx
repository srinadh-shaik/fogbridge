import { useState } from "react";
import type { Trip } from "./JourneyFinder";
import { time } from "./model";

type Fields={ source:string; transfer:string; target:string; date:string; transfer_minutes:string };
type Entry={fields:Fields; auto:boolean};
const key="fogbridge.searches.v1";
function load():Entry[]{
  try{
    const list:unknown=JSON.parse(localStorage.getItem(key)??"[]");
    return Array.isArray(list)?list.filter(x=>typeof x?.auto==="boolean" &&
      ["source","target","transfer","date","transfer_minutes"].every(k=>typeof x.fields?.[k]==="string")).slice(0,5):[];
  }catch{return []}
}
export function Favourites({current,restore,busy,canSave}:{current:Entry;restore:(item:Entry)=>void;busy:boolean;canSave:boolean}){
  const [list,setList]=useState(load);
  const [note,setNote]=useState("");
  function put(items:Entry[]){
    setList(items);
    try{
      localStorage.setItem(key,JSON.stringify(items));
      setNote(items.length?"Saved on this device":"Saved searches cleared");
    }catch{setNote("Browser storage unavailable. Changes last until you leave this screen.")}
  }
  if(!canSave&&!list.length&&!note)return null;
  const same=(x:Entry)=>JSON.stringify(x)===JSON.stringify(current);
  return <div className="savedTrips">
    {canSave&&<button disabled={busy||list.some(same)} onClick={()=>put([current,...list].slice(0,5))}>{list.some(same)?"✓ Saved":"+ Save search"}</button>}
    {list.map(({fields:f,auto},i)=><button key={i} disabled={busy} onClick={()=>{restore({fields:f,auto});setNote("Search loaded. Select Find trains to refresh results.")}}>{f.source} → {auto?"":f.transfer+" → "}{f.target} · {f.date} · {f.transfer_minutes} min</button>)}
    {!!list.length&&<button onClick={()=>put([])}>Clear saved</button>}
    <span role="status">{note}</span>
  </div>
}
export function Compare({options,names}:{options:Trip[];names:Record<string,string>}){
  const [picked,set]=useState<Trip[]>([]);
  if(options.length<2)return null;
  return <details className="compareTrips">
    <summary>Compare journeys · {picked.length} of 3 selected</summary>
    <p>Choose up to three past journeys. Spare time assumes both trains run on schedule.</p>
    <div className="comparePick">{options.map((t,i)=><label key={i}><input type="checkbox" checked={picked.includes(t)} disabled={picked.length===3&&!picked.includes(t)} onChange={e=>set(e.target.checked?[...picked,t]:picked.filter(v=>v!==t))}/>
      {t.incoming.scheduled_departure.slice(11,16)} · {names[t.incoming.destination]||t.incoming.destination} · {t.incoming.train_number} → {t.onward.train_number}
    </label>)}</div>
    <div className="compareGrid" aria-live="polite">{picked.map((t,i)=>{
      const mins=(Date.parse(t.onward.scheduled_arrival)-Date.parse(t.incoming.scheduled_departure))/60000;
      return <div key={i}><strong>Via {names[t.incoming.destination]||t.incoming.destination}</strong>
      <p>{t.incoming.train_number} → {t.onward.train_number}</p>
      <b>{Math.floor(mins/60)}h {mins%60}m total</b>
      <p>Leave {time(t.incoming.scheduled_departure)}<br/>Arrive {time(t.onward.scheduled_arrival)}</p>
      <p>{t.scheduled_gap_minutes} min between trains<br/>{t.transfer_minutes} min to change</p>
      <strong>{t.remaining_margin_minutes} min spare</strong>
      <p>{t.history_runs==null?"Past trip count unavailable":t.history_runs+" earlier runs"}</p>
      <button onClick={()=>set(picked.filter(v=>v!==t))}>Remove</button></div>
    })}</div>
  </details>
}
