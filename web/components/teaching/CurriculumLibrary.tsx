"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BookOpen, RefreshCw, Search } from "lucide-react";
import MarkdownRenderer from "@/components/common/MarkdownRenderer";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { education } from "./education-api";
import { t as interfaceT, useTeachingLocale, useCourseTranslation } from "./teaching-i18n";

type Source = { library:string;subject_filter:string;record_count:number;units:Array<{title:string;records:number}>;grades:Array<{grade:string;records:number}>;documents:Array<{id:string;title:string;bytes:number}>;updated_at:string|null };
import CourseHierarchy,{initialPath,type ClassifiedCourse,type CoursePath,type Taxonomy} from './CourseHierarchy';

type GrammarPoint = {id:string;stage:string;group:string;group_title:string;title:string;material_count:number;practice_count?:number;material_unit?:string;coverage_status:string};
type GrammarSource = {id:string;title:string;url:string;route:string};
type Course = ClassifiedCourse&{knowledge_points?:GrammarPoint[];grammar_sources?:GrammarSource[];course_version_id:string;title:string;level:string;curriculum_key:string|null;scope_note:string|null;sources:Source[];material_count:number;assessment_published:number;assessment_configured:boolean};
type Catalog = {taxonomy:Taxonomy;courses:Course[];updated_at:string;material_count:number;snapshot_id:string};
type Row = {id:string;title:string;preview:string;source_grade:string;source_difficulty:string;state:string};
type Detail = {id:string;title:string;prompt:string;options:unknown[];lecture:string;explanation:string|null;answer:unknown;answer_status:string;hold_reason:string|null;source_name:string;issues:string[];figures:Array<{kind:string;key:string;field:string}>;worked_example?:{prompt:string;answer:string;explanation:string;status:string}};
const control="rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 py-2.5 text-sm disabled:opacity-50";
const names:Record<string,string>={"im-g4-full":"IM 四年级完整课时","im-g4-u1":"IM 四年级第一单元","math-content-review":"数与结构拓展讲义","math-competition":"进阶数学专题","harp-competition":"AMC / AIME 竞赛题源","historical-puzzle-books":"经典数学趣题","scienceqa":"ScienceQA 学科资料","qasc":"多步科学推理","world-history-1500":"1500 年以前的世界史","us-newspapers-primary-source":"历史报纸原始资料"};

function ReadingText({content}:{content:string}) {
  // Source text stays inert. Bound figures render separately through the
  // authenticated image API; source-supplied HTML and Mermaid never execute.
  const text=content.replace(/\[asy\][\s\S]*?\[\/asy\]/gi,interfaceT("图形见本页配图。"))
    .replace(/!\[([^\]]*)\]\([^)]*\)/g,"[$1]");
  return <div className="min-w-0 overflow-x-auto break-words"><MarkdownRenderer content={text} allowHtml={false} enableMermaid={false} variant="prose"/></div>;
}

function MaterialFigure({url,title}:{url:string;title:string}) {
  const [failed,setFailed]=useState(false);
  return failed?<p role="alert" className="my-4 rounded-xl border border-[var(--border)] p-4 text-sm">{interfaceT("配图暂时无法读取，请刷新重试。")}</p>:
    <figure className="my-5">
      <img src={url} alt={title} onError={()=>setFailed(true)} className="mx-auto h-auto max-w-full rounded-lg bg-white object-contain"/>
      <figcaption className="mt-2 text-center text-sm"><a href={url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-4">{interfaceT("查看原尺寸图片（新窗口）")}</a></figcaption>
    </figure>;
}

export default function CurriculumLibrary() {
  const {i18n}=useTeachingLocale();const auth=useAuthStatus();
  const [path,setPath]=useState<CoursePath>(initialPath),[language,setLanguage]=useState(i18n.language==='zh-Hant'?'zh-Hant':i18n.language.startsWith('zh')?'zh':'en');
  const [data,setData]=useState<Catalog|null>(null),[version,setVersion]=useState("");
  const [sourceIndex,setSourceIndex]=useState(0),[unit,setUnit]=useState(""),[grade,setGrade]=useState("");
  const [input,setInput]=useState(""),[query,setQuery]=useState(""),[page,setPage]=useState(0),[refresh,setRefresh]=useState(0);
  const [rows,setRows]=useState<Row[]>([]),[total,setTotal]=useState(0),[loading,setLoading]=useState(false),[error,setError]=useState("");
  const [recordId,setRecordId]=useState(""),[detail,setDetail]=useState<Detail|null>(null),[detailLoading,setDetailLoading]=useState(false);
  const [documentName,setDocumentName]=useState(""),[document,setDocument]=useState<{title:string;content:string}|null>(null);
  const course=data?.courses.find(c=>c.course_version_id===version);
  const source=course?.sources[sourceIndex];
  const teachingLanguage=course?.language_policy==='english_only'?'en':language;
  const t=useCourseTranslation(teachingLanguage);
  const prefix=`curriculum/courses/${encodeURIComponent(version)}`;

  useEffect(()=>{
    let live=true;setError("");
    education<Catalog>("curriculum").then(value=>{if(!live)return;setData(value);setVersion(old=>{const requested=old||new URLSearchParams(window.location.search).get("course")||"";const id=value.courses.some(c=>c.course_version_id===requested)?requested:(value.courses.find(c=>c.material_count>0)?.course_version_id||"");const c=value.courses.find(c=>c.course_version_id===id);if(c)setPath({category:c.category,discipline:c.discipline,stage:c.stages[0]});return id;});})
      .catch(e=>{if(live)setError(e.message);});
    return()=>{live=false;};
  },[refresh]);
  useEffect(()=>{
    let live=true;setRows([]);setTotal(0);setDetail(null);setRecordId("");setDocument(null);setDocumentName("");
    if(!source||source.documents.length){setLoading(false);return;}
    setLoading(true);setError("");
    const params=new URLSearchParams({library:source.library,subject:source.subject_filter,page:String(page),q:query,unit,grade,stage:path.stage});
    education<{items:Row[];total:number}>(`${prefix}/records?${params}`).then(value=>{if(live){setRows(value.items);setTotal(value.total);}})
      .catch(e=>{if(live)setError(e.message);}).finally(()=>{if(live)setLoading(false);});
    return()=>{live=false;};
  },[version,sourceIndex,source?.library,source?.subject_filter,page,query,unit,grade,refresh,path.stage]);
  useEffect(()=>{
    let live=true;setDetail(null);setDocument(null);setError("");
    if(!recordId&&!documentName){setDetailLoading(false);return;}
    setDetailLoading(true);
    const path=recordId?`${prefix}/records/${recordId}`:`${prefix}/documents/${encodeURIComponent(source?.library||"")}/${encodeURIComponent(documentName)}`;
    education<Detail&{content:string}>(path+(recordId?'?language='+teachingLanguage:'')).then(value=>{if(live){if(recordId)setDetail(value);else setDocument(value);}})
      .catch(e=>{if(live)setError(e.message);}).finally(()=>{if(live)setDetailLoading(false);});
    return()=>{live=false;};
  },[version,recordId,documentName,source?.library,refresh,teachingLanguage]);

  function resetFilters(){setPage(0);setUnit("");setGrade("");setInput("");setQuery("");setRecordId("");setDocumentName("");}
  function selectCourse(value:string){setVersion(value);setSourceIndex(0);resetFilters();}
  const reading=Boolean(recordId||documentName);
  const updated=data?new Date(data.updated_at).toLocaleString():"";
  return <div className="h-full overflow-auto"><main className="mx-auto max-w-7xl px-5 py-8 md:px-9 md:py-10">
    <header className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border)] pb-6">
      <div><p className="mb-2 text-xs text-[var(--primary)]">DeepTutor · {t("学习资料")}</p><h1 className="text-3xl font-semibold tracking-tight">{t("课程与资料")}</h1><p className="mt-3 max-w-2xl text-sm leading-7 text-[var(--muted-foreground)]">{t("按课程、单元和来源年级阅读最新资料，也可以带着问题与导师讨论。")}</p></div>
      <button className={`${control} inline-flex items-center gap-2`} onClick={()=>setRefresh(v=>v+1)}><RefreshCw size={16}/>{t("刷新资料")}</button>
    </header>
    {data&&<p className="my-5 text-sm text-[var(--muted-foreground)]">{t("{{courses}} 门课程 · {{count}} 条可读资料",{courses:data.courses.length,count:data.material_count.toLocaleString()})}<span className="mt-1 block text-xs">{t("资料更新：{{time}}",{time:updated})}</span></p>}
    {error&&<p role="alert" className="my-4 rounded-xl border border-[var(--border)] bg-[var(--secondary)] p-4 text-sm">{error}</p>}
    {!data&&!error&&<p role="status" className="py-6 text-sm">{t("正在读取课程内容…")}</p>}
    {data&&<div className="grid items-start gap-7 lg:grid-cols-[320px_minmax(0,1fr)]">
      <nav aria-label={t("课程目录")} className="min-w-0 space-y-4 lg:border-r lg:border-[var(--border)] lg:pr-5">
        <CourseHierarchy compact taxonomy={data.taxonomy} courses={data.courses} path={path} selected={version} onPath={next=>{setPath(next);setVersion('');setSourceIndex(0);resetFilters();}} onCourse={selectCourse}/>
      </nav>
      <section className="min-w-0">
        {course&&<><div className="mb-4"><label className="text-xs">{t('教学语言')}{course.language_policy==='english_only'?<p className="mt-2 text-sm">English</p>:<select aria-label={t('教学语言')} className={`${control} ml-3`} value={language} onChange={e=>setLanguage(e.target.value)}><option value="en">English</option><option value="zh">简体中文</option><option value="zh-Hant">繁體中文</option></select>}</label></div><h2 className="text-xl font-semibold">{t(course.title)}</h2><p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">{t(course.scope_note||course.level)}</p>
          <p className="my-5 rounded-xl bg-[var(--secondary)] px-4 py-3 text-xs leading-6">{t("资料已开放学习，原题与讲解保留审核状态。正式测评仅使用已审核题目。")} {t("本课程已审核题目：{{count}}",{count:course.assessment_published})}</p>
        </>}
        {course?.knowledge_points&&!reading&&<section aria-label="Grammar knowledge points" className="my-6 border-y border-[var(--border)] py-5">
          <h3 className="text-lg font-semibold">Grammar knowledge points</h3>
          <p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">Reviewed materials are available where listed. A listed target does not mean full coverage or mastered skills. Grade suggestions are learning guides, not CEFR levels.</p>
          <div className="mt-4 divide-y divide-[var(--border)]">
            {Array.from(new Set(course.knowledge_points.filter(n=>n.stage===path.stage).map(n=>n.group))).map(group=>{
              const points=course.knowledge_points!.filter(n=>n.stage===path.stage&&n.group===group);
              return <details key={group} className="py-3"><summary className="cursor-pointer font-medium leading-6">{points[0].group_title} <span className="text-xs font-normal text-[var(--muted-foreground)]">· {points.length} targets</span></summary>
                <ul className="mt-3 space-y-3">{points.map(point=><li key={point.id} className="min-w-0 rounded-lg border border-[var(--border)] p-3">
                  <p className="break-words text-sm font-medium">{point.title}</p>
                  <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">{point.material_count?`${point.material_count} partial learning materials · ${point.practice_count||0} choice exercises`:"Materials in preparation"}</p>
                  {point.material_count>0&&<button className={`${control} mt-3`} onClick={()=>{setUnit(point.material_unit||"");setGrade("");setInput("");setQuery("");setPage(0);}}>Read these materials</button>}
                </li>)}</ul>
              </details>;
            })}
          </div>
          <details className="mt-5"><summary className="cursor-pointer text-sm font-medium">Research sources and external learning</summary><ul className="mt-3 space-y-3">{course.grammar_sources?.map(link=><li key={link.id} className="text-sm leading-6"><a className="underline underline-offset-4" href={link.url} target="_blank" rel="noopener noreferrer">{link.title}</a><p className="text-xs text-[var(--muted-foreground)]">{link.route}</p></li>)}</ul></details>
        </section>}
        {course&&!course.sources.length&&<p className="py-5 text-sm">{t("此课程暂未关联可供当前账号阅读的资料。已有作答记录保留。")}</p>}
        {source&&!reading&&<>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="min-w-0 text-sm">{t("资料来源")}<select className={`${control} mt-2 w-full`} value={sourceIndex} onChange={e=>{setSourceIndex(Number(e.target.value));resetFilters();}}>{course?.sources.map((s,i)=><option key={s.library+s.subject_filter} value={i}>{course?.course_version_id==="cv-english-grammar-1.0.0"?"Grammar reviewed family materials":t(names[s.library]||s.library)} · {(s.record_count+s.documents.length).toLocaleString()}</option>)}</select></label>
            {!source.documents.length&&<label className="min-w-0 text-sm">{t("单元或主题")}<select className={`${control} mt-2 w-full`} value={unit} onChange={e=>{setUnit(e.target.value);setPage(0);}}><option value="">{t("全部单元")}</option>{source.units.map(u=><option key={u.title} value={u.title}>{u.title} · {u.records}</option>)}</select></label>}
          </div>
          {!source.documents.length&&<form className="mt-4 flex flex-wrap items-end gap-3" onSubmit={e=>{e.preventDefault();setQuery(input.trim());setPage(0);}}>
            {source.grades.some(g=>g.grade)&&<label className="text-sm">{t("来源年级")}<select className={`${control} mt-2 block`} value={grade} onChange={e=>{setGrade(e.target.value);setPage(0);}}><option value="">{t("全部来源年级")}</option>{source.grades.filter(g=>g.grade&&data?.taxonomy.stages.find(s=>s.id===path.stage)?.grades.includes(Number(g.grade.replace(/grade|g| /gi,'')))).map(g=><option key={g.grade} value={g.grade}>{g.grade} · {g.records}</option>)}</select></label>}
            <label className="min-w-0 flex-1 text-sm">{t("查找资料")}<input className={`${control} mt-2 w-full`} value={input} maxLength={200} onChange={e=>setInput(e.target.value)}/></label><button className={`${control} inline-flex items-center gap-2`}><Search size={16}/>{t("搜索")}</button>
          </form>}
          {loading?<p role="status" className="py-8 text-sm">{t("正在读取资料…")}</p>:<>
            {source.documents.length>0?<div className="mt-5 divide-y divide-[var(--border)]">{source.documents.map(d=><button key={d.id} onClick={()=>setDocumentName(d.id)} className="flex w-full items-center gap-3 py-4 text-left text-sm hover:text-[var(--primary)]"><BookOpen size={17} className="shrink-0"/><span className="min-w-0 break-words">{d.title}</span></button>)}</div>:<>
              <p className="mt-5 text-xs text-[var(--muted-foreground)]">{t("找到 {{count}} 条资料",{count:total.toLocaleString()})}</p>
              <div className="mt-2 divide-y divide-[var(--border)]">{rows.map(row=><button key={row.id} onClick={()=>setRecordId(row.id)} className="block w-full py-5 text-left"><span className="block text-base font-medium leading-7 text-[var(--foreground)] hover:text-[var(--primary)]">{row.title}</span><span className="mt-2 line-clamp-2 block break-words text-sm leading-6 text-[var(--muted-foreground)]">{row.preview}</span><span className="mt-2 block text-xs text-[var(--muted-foreground)]">{[row.source_grade,row.source_difficulty].filter(Boolean).join(" · ")} · {t(row.state==="needs_fact_check"?"答案待核查":"学习参考")}</span></button>)}</div>
              {!rows.length&&!error&&<p className="py-6 text-sm">{t("当前筛选没有资料，请更换单元或关键词。")}</p>}
              <div className="mt-5 flex flex-wrap items-center gap-4"><button className={control} disabled={page===0} onClick={()=>setPage(p=>p-1)}>{t("上一页")}</button><span className="text-sm">{page+1} / {Math.max(1,Math.ceil(total/20))}</span><button className={control} disabled={(page+1)*20>=total} onClick={()=>setPage(p=>p+1)}>{t("下一页")}</button></div>
            </>}
          </>}
        </>}
        {reading&&<article className="min-w-0">
          <button className={`${control} mb-5 inline-flex items-center gap-2`} onClick={()=>{setRecordId("");setDocumentName("");}}><ArrowLeft size={16}/>{t("返回资料列表")}</button>
          {detailLoading&&<p role="status" className="py-5 text-sm">{t("正在读取资料…")}</p>}
          {document&&<><p className="mb-4 text-xs text-[var(--muted-foreground)]">{t('原始资料保留原文，可在 Chat 中选择教学语言讨论。')}</p><h3 className="mb-5 break-words text-xl font-semibold">{document.title}</h3><ReadingText content={document.content}/></>}
          {detail&&<>
            <h3 className="mb-3 text-xl font-semibold leading-8">{detail.title}</h3><p className="mb-6 break-words text-xs text-[var(--muted-foreground)]">{t("来源")}：{detail.source_name}</p>
            {detail.hold_reason&&<p role="alert" className="mb-5 rounded-xl border border-amber-500/50 bg-amber-500/10 p-4 text-sm leading-7">{t("这条资料的答案正在核查，暂不展示原答案与解答。")} {detail.hold_reason}</p>}
            <ReadingText content={detail.prompt||""}/>
            {detail.options?.length>0&&<ol className="my-5 list-inside list-decimal space-y-2 text-sm">{detail.options.map((o,i)=><li key={i}>{course?.course_version_id==="cv-english-grammar-1.0.0"?<ReadingText content={String(o)}/>:String(o)}</li>)}</ol>}
            {detail.figures.filter(f=>f.field!=="explanation").map(f=><MaterialFigure key={f.kind+f.key} title={detail.title} url={`/api/edu/${prefix}/records/${detail.id}/images/${f.kind}/${f.key}`}/>)}
            {detail.lecture&&<section className="mt-7 border-t border-[var(--border)] pt-5"><h4 className="mb-4 font-semibold">{t("概念与背景")}</h4><ReadingText content={detail.lecture}/></section>}
            {!detail.hold_reason&&(detail.answer||detail.explanation)&&<details className="mt-7 rounded-xl border border-[var(--border)] p-5"><summary className="cursor-pointer text-sm font-medium">{detail.answer_status==="family_ai_reviewed"?"View family learning explanation (AI reviewed)":t("查看参考解答（待审核）")}</summary><div className="mt-5 space-y-5">{detail.answer!=null&&<ReadingText content={typeof detail.answer==="string"?detail.answer:JSON.stringify(detail.answer)}/>}<ReadingText content={detail.explanation||""}/>{detail.figures.filter(f=>f.field==="explanation").map(f=><MaterialFigure key={f.kind+f.key} title={detail.title} url={`/api/edu/${prefix}/records/${detail.id}/images/${f.kind}/${f.key}`}/>)}</div></details>}
            {detail.worked_example&&<section className="mt-7 border-t border-[var(--border)] pt-5"><h4 className="mb-4 font-semibold">{t("配套讲解例题（待审核）")}</h4><ReadingText content={detail.worked_example.prompt}/><details className="mt-4"><summary className="cursor-pointer text-sm">{t("展开例题讲解")}</summary><div className="mt-4"><ReadingText content={detail.worked_example.explanation}/></div></details></section>}
            {auth.role==="student"&&<Link href={`/home?course=${encodeURIComponent(version)}&material=${detail.id}`} className={`${control} mt-7 inline-block`}>{t("带着这份资料向导师提问")}</Link>}
          </>}
        </article>}
      </section>
    </div>}
  </main></div>;
}
