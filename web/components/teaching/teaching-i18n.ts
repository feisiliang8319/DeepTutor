"use client";
import {useEffect,useState} from "react";
import {ensureLanguage,normalizeLanguage} from "@/i18n/init";
import i18n from "i18next";
import { useTranslation } from "react-i18next";
export function useTeachingLocale(){ return useTranslation(); }
export function t(source:string,values:Record<string,unknown>={}){ return String(i18n.t("teaching."+source,{defaultValue:source,...values})); }

export function useCourseTranslation(language?:string){
 const {i18n:instance}=useTeachingLocale();const [,render]=useState(0);
 const current=normalizeLanguage(language||instance.language);
 useEffect(()=>{let active=true;void ensureLanguage(current).then(()=>{if(active)render(v=>v+1);}).catch(error=>console.error('Teaching language could not be loaded',error));return()=>{active=false;};},[current]);
 return (source:string,values:Record<string,unknown>={})=>String(instance.t('teaching.'+source,{defaultValue:source,lng:current,...values}));
}
