"use client";
import {useEffect,useRef,useState} from "react";
import {Volume2,Pause,Play,Square} from "lucide-react";
import {apiFetch,apiUrl} from "@/lib/api";
import {useTeachingLocale} from "./teaching-i18n";

import {splitSpeechText} from "./speech-chunks";

const STOP_EVENT="teaching-read-aloud-stop";
export default function ReadAloud({text,language,disabled=false}:{text:string;language?:string;disabled?:boolean}){
 const {i18n}=useTeachingLocale();
 const zh=(language||i18n.language).startsWith("zh");
 const copy=zh?{read:"朗读",pause:"暂停朗读",resume:"继续朗读",stop:"停止朗读",loading:"正在生成语音…",failed:"朗读失败，请稍后重试。"}:{read:"Read aloud",pause:"Pause reading",resume:"Resume reading",stop:"Stop reading",loading:"Generating speech…",failed:"Reading failed. Please try again."};
 const [state,setState]=useState<"idle"|"loading"|"playing"|"paused">("idle"),[error,setError]=useState("");
 const audio=useRef<HTMLAudioElement|null>(null),url=useRef<string|null>(null),request=useRef<AbortController|null>(null),generation=useRef(0);
 function release(){if(audio.current){audio.current.onended=null;audio.current.onerror=null;audio.current.pause();audio.current=null;}if(url.current){URL.revokeObjectURL(url.current);url.current=null;}}
 function stop(){generation.current++;request.current?.abort();request.current=null;release();setState("idle");}
 useEffect(()=>{window.addEventListener(STOP_EVENT,stop);return()=>{window.removeEventListener(STOP_EVENT,stop);generation.current++;request.current?.abort();release();};},[]);
 useEffect(()=>{stop();setError("");},[text,language,disabled]);
 async function start(){
  window.dispatchEvent(new Event(STOP_EVENT));setError("");const run=++generation.current;
  // Bound each request so the provider never silently truncates long answers.
  const chunks=splitSpeechText(text);
  let index=0;
  async function next(){
   if(run!==generation.current)return;
   release();if(index>=chunks.length){setState("idle");return;}
   setState("loading");const abort=new AbortController();request.current=abort;
   try{
    const res=await apiFetch(apiUrl("/api/v1/voice/tts"),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text:chunks[index++],format:"wav"}),signal:abort.signal});
    if(!res.ok)throw new Error(`HTTP ${res.status}`);
    const blob=await res.blob();if(run!==generation.current)return;
    if(!blob.size||!blob.type.startsWith("audio/"))throw new Error("Invalid speech response");
    url.current=URL.createObjectURL(blob);const player=new Audio(url.current);audio.current=player;
    player.onended=()=>{void next();};player.onerror=()=>{if(run===generation.current){stop();setError(copy.failed);}};
    await player.play();if(run===generation.current)setState("playing");
   }catch(e){if(run===generation.current&&!abort.signal.aborted){stop();setError(`${copy.failed}${e instanceof Error&&/^HTTP \d{3}$/.test(e.message)?` (${e.message})`:""}`);}}
  }
  await next();
 }
 async function toggle(){if(state==="playing"){audio.current?.pause();setState("paused");}else if(state==="paused"){try{await audio.current?.play();setState("playing");}catch{stop();setError(copy.failed);}}else if(state==="idle")await start();}
 const label=state==="playing"?copy.pause:state==="paused"?copy.resume:state==="loading"?copy.loading:copy.read;
 const Icon=state==="playing"?Pause:state==="paused"?Play:Volume2;
 return <div className="mt-3 flex min-h-9 flex-wrap items-center gap-2 text-xs"><button type="button" disabled={disabled||!text.trim()||state==="loading"} onClick={()=>void toggle()} aria-label={label} className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-[var(--border)] px-3 py-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--primary)] disabled:opacity-50"><Icon size={15}/>{label}</button>{state!=="idle"&&<button type="button" onClick={stop} aria-label={copy.stop} className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-2"><Square size={14}/>{copy.stop}</button>}{error&&<span role="alert" className="text-red-700">{error}</span>}</div>;
}
