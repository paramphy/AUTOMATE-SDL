import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import type {ReactNode} from 'react'
import {Link,NavLink,Route,Routes,useLocation} from 'react-router-dom'
import {Activity,AlertCircle,Boxes,Cpu,FlaskConical,Gauge,LayoutDashboard,Menu,RefreshCw,Settings,Pause,Play,Square,Upload,CheckCircle2,Circle,LoaderCircle,ArrowRight,Database} from 'lucide-react'
import {api} from './api'
import type {Health,Instrument,Machine,Experiment,Task,PlannedStep} from './types'

const nav=[['/','Dashboard',LayoutDashboard],['/campaigns','Campaigns',FlaskConical],['/experiments','Experiments',Activity],['/machines','Machines',Cpu],['/instruments','Instruments',Boxes],['/tasks','Tasks & Queue',Gauge],['/data','Data & Files',Database],['/users','Users & Access',Activity],['/settings','Settings',Settings]] as const
const status=(s?:string|null,online?:boolean|null)=>{if(online===true)return'Online';if(online===false)return'Offline';if(!s)return'Unknown';const v=s.toLowerCase();if(['online','ready','idle','available','connected'].includes(v))return'Online';if(['offline','disconnected'].includes(v))return'Offline';if(['error','fault'].includes(v))return'Error';if(['busy','running'].includes(v))return'Busy';return s}
function Pill({v}:{v:string}){return <span className={'pill '+v.toLowerCase().replace(/ /g,'-')}>{v}</span>}
function Empty({children}:{children:ReactNode}){return <div className="empty">{children}</div>}
function Stat({icon,label,value,hint}:{icon:ReactNode;label:string;value:number;hint:string}){return <div className="stat"><div>{icon}</div><small>{label}</small><strong>{value}</strong><em>{hint}</em></div>}
function heartbeat(value?:string|null){if(!value)return'No heartbeat received';const d=new Date(value);return Number.isNaN(d.getTime())?'Invalid timestamp':d.toLocaleString()}


type ExperimentPanelProps = {
 e: Experiment
 busyAction: string
 onControl: (id:string, action:'start'|'pause'|'resume'|'abort') => void
 onDemoTaskAction: (taskId:string, action:'confirm'|'complete') => void
}
function ExperimentPanel({e,busyAction,onControl,onDemoTaskAction}:ExperimentPanelProps){
 const state=(e.status||'').toLowerCase().replace(/-/g,'_').replace(/ /g,'_')
 const isTerminal=state==='completed'||state==='aborted'
 const canStart=state==='ready'||state==='planned'
 const canPause=state==='running'
 const canResume=state==='paused'
 const actionBusy=(action:string)=>busyAction===`${e.experiment_id}:${action}`
 return <section className="panel experiment-card">
  <div className="experiment-head">
   <div><h3>{e.name||e.experiment_id}</h3><small>{e.experiment_id}</small></div>
   <Pill v={state.replace(/_/g,' ')||'unknown'}/>
  </div>
  <div className="experiment-control-panel">
   <div className="experiment-control-heading">
    <b>Experiment controls</b>
    <small>{state==='paused'?'Workflow paused — no new tasks will be issued.':state==='aborted'?'Workflow permanently aborted.':state==='completed'?'All experiment steps completed.':state==='running'?'Workflow running — stations execute their assigned tasks independently.':canStart?'Ready to start the experiment workflow.':`Current state: ${state||'unknown'}. Only valid actions are enabled.`}</small>
   </div>
   <div className="experiment-actions" aria-label={`Controls for ${e.experiment_id}`}>
    <button type="button" className="action primary" disabled={!canStart||!!busyAction} onClick={()=>onControl(e.experiment_id,'start')}><Play size={14}/> Run</button>
    <button type="button" className="action" disabled={!canPause||!!busyAction} onClick={()=>onControl(e.experiment_id,'pause')}><Pause size={14}/> Pause</button>
    <button type="button" className="action primary" disabled={!canResume||!!busyAction} onClick={()=>onControl(e.experiment_id,'resume')}><Play size={14}/> Resume</button>
    <button type="button" className="action danger" disabled={isTerminal||!!busyAction} onClick={()=>onControl(e.experiment_id,'abort')}><Square size={13}/> Abort</button>
   </div>
  </div>
  <div className="task-list">
   {e.tasks?.length?e.tasks.map(t=><div className="task-row" key={t.task_id}>
    <div><b>{t.name}</b><small>{t.machine_id} · {t.task_id}</small>
     {t.status.toLowerCase()==='pending'&&<small className="waiting">Pending — station may be waiting for sample-loading confirmation.</small>}
     {t.error&&<small className="error-text">{t.error}</small>}
    </div>
    <div className="task-state-actions"><Pill v={t.status}/>
     {t.machine_id==='DEMO-PC'&&t.status.toLowerCase()==='pending'&&<button className="action primary" disabled={!!busyAction} onClick={()=>onDemoTaskAction(t.task_id,'confirm')}>Confirm sample loaded</button>}
     {t.machine_id==='DEMO-PC'&&t.status.toLowerCase()==='running'&&<button className="action" disabled={!!busyAction} onClick={()=>onDemoTaskAction(t.task_id,'complete')}>Simulate completion</button>}
    </div>
   </div>):<Empty>No tasks issued yet. Run the experiment to begin sequential task generation.</Empty>}
  </div>
 </section>
}

function ExperimentQuickControls({e,onControl,busyAction}:{e:Experiment;onControl:(id:string,action:'start'|'pause'|'resume'|'abort')=>void;busyAction:string}){
 const state=(e.status||'').toLowerCase().replace(/-/g,'_').replace(/ /g,'_')
 const terminal=state==='completed'||state==='aborted'
 return <div className="quick-experiment-controls" aria-label={`Controls for ${e.experiment_id}`}>
  <button type="button" className="action primary" disabled={!['ready','planned'].includes(state)||!!busyAction} onClick={()=>onControl(e.experiment_id,'start')}><Play size={13}/> Run</button>
  <button type="button" className="action" disabled={state!=='running'||!!busyAction} onClick={()=>onControl(e.experiment_id,'pause')}><Pause size={13}/> Pause</button>
  <button type="button" className="action primary" disabled={state!=='paused'||!!busyAction} onClick={()=>onControl(e.experiment_id,'resume')}><Play size={13}/> Resume</button>
  <button type="button" className="action danger" disabled={terminal||!!busyAction} onClick={()=>onControl(e.experiment_id,'abort')}><Square size={12}/> Abort</button>
 </div>
}


function WorkflowDiagram({tasks,plannedSteps=[]}:{tasks:Task[];plannedSteps?:PlannedStep[]}){
 const normalized=(value:string)=>value.trim().toLowerCase().replace(/[- ]/g,'_')
 const plan=plannedSteps.length?plannedSteps:tasks.map(t=>({step_id:t.step_id||t.task_id,name:t.name,operation:t.operation||'',machine_id:t.machine_id||''}))
 if(!plan.length)return <div className="workflow-empty">The experiment plan is unavailable. Re-import the experiment YAML to display its full workflow.</div>
 const taskByStep=new Map<string,Task>()
 tasks.forEach(task=>{if(task.step_id)taskByStep.set(task.step_id,task)})
 const stages=plan.map((step,index)=>{
  const task=taskByStep.get(step.step_id)
  const taskState=task?normalized(task.status):''
  const kind=taskState==='completed'?'completed':taskState==='running'?'running':taskState==='failed'?'failed':taskState==='pending'?'waiting':taskState==='cancelled'?'skipped':'upcoming'
  const label=kind==='waiting'?'Awaiting station':kind==='upcoming'?'Not yet issued':kind==='skipped'?'Not executed':taskState.replace(/_/g,' ')
  const Icon=kind==='completed'?CheckCircle2:kind==='running'?LoaderCircle:kind==='failed'?AlertCircle:kind==='waiting'?Circle:Circle
  return {step,task,index,kind,label,Icon}
 })
 const completed=stages.filter(stage=>stage.kind==='completed').length
 const progress=Math.round(completed/plan.length*100)
 return <div className="workflow-wrap">
  <div className="workflow-progress-label"><span>{completed} of {plan.length} workflow steps completed</span><span>{progress}%</span></div>
  <div className="workflow-progress"><span style={{width:`${progress}%`}}/></div>
  <div className="workflow-track" role="list" aria-label="Complete experiment workflow">
   {stages.map(({step,task,index,kind,label,Icon})=><div className="workflow-step-group" key={step.step_id}>
    <div className={`workflow-step ${kind}`} role="listitem" aria-label={`${step.name}: ${label}`}>
     <div className="workflow-step-icon"><Icon size={17}/></div>
     <b>{step.name||step.operation||`Step ${index+1}`}</b>
     <span className="workflow-step-status">{label}</span>
     <small>{step.operation||'Operation'}</small>
     {step.machine_id&&<small>{step.machine_id}</small>}
     {task?.error&&<small className="workflow-error">{task.error}</small>}
    </div>
    {index<stages.length-1&&<ArrowRight className="workflow-arrow" size={17}/>}
   </div>)}
  </div>
 </div>
}

function DashboardExperiment({e,busyAction,onControl}:{e:Experiment;busyAction:string;onControl:(id:string,action:'start'|'pause'|'resume'|'abort')=>void}){
 const state=(e.status||'').toLowerCase().replace(/[- ]/g,'_')
 return <section className="panel dashboard-experiment">
  <div className="dashboard-experiment-head">
   <div><h3>{e.name||e.experiment_id}</h3><small>{e.experiment_id}</small></div>
   <div className="dashboard-experiment-meta"><Pill v={state.replace(/_/g,' ')||'unknown'}/><Link to="/experiments">Details →</Link></div>
  </div>
  <WorkflowDiagram tasks={e.tasks||[]} plannedSteps={e.planned_steps||[]}/>
  <ExperimentQuickControls e={e} onControl={onControl} busyAction={busyAction}/>
 </section>
}

export default function App(){
 const [machines,setMachines]=useState<Machine[]>([]),[instruments,setInstruments]=useState<Instrument[]>([]),[health,setHealth]=useState<Health|null>(null),[experiments,setExperiments]=useState<Experiment[]>([]),[tasks,setTasks]=useState<Task[]>([]),[error,setError]=useState(''),[loading,setLoading]=useState(true),[updated,setUpdated]=useState<Date|null>(null),[mobile,setMobile]=useState(false),[busyAction,setBusyAction]=useState(''),[notice,setNotice]=useState(''),[yamlFile,setYamlFile]=useState<File|null>(null)
 const loc=useLocation()
 const scrollBeforeRefresh=useRef<number|null>(null)
 const refreshInFlight=useRef(false)
 useLayoutEffect(()=>{
  if(scrollBeforeRefresh.current!==null){
   window.scrollTo(0,scrollBeforeRefresh.current)
   scrollBeforeRefresh.current=null
  }
 },[machines,instruments,experiments,tasks])
 async function load(){
  if(refreshInFlight.current)return
  refreshInFlight.current=true
  setError('')
  try{
   const [m,i,h,e,t]=await Promise.all([api.machines(),api.instruments(),api.health(),api.experiments(),api.tasks()])
   scrollBeforeRefresh.current=window.scrollY
   setMachines(m);setInstruments(i);setHealth(h);setExperiments(e);setTasks(t);setUpdated(new Date())
  }catch(e){setError(e instanceof Error?e.message:'API error')}
  finally{setLoading(false);refreshInFlight.current=false}
 }
 useEffect(()=>{void load();const t=window.setInterval(()=>void load(),5000);return()=>window.clearInterval(t)},[])
 useEffect(()=>setMobile(false),[loc.pathname])
 const title=nav.find(n=>n[0]===loc.pathname)?.[1]??'SDL Control Center'
 const instrumentState=(i:Instrument)=>{const raw=(i.status||'').trim().toLowerCase();if(['error','fault','failed','needs_attention'].includes(raw))return'error';if(i.is_alive===true)return'online';if(i.is_alive===false)return'offline';if(['online','ready','idle','available','connected','busy','running'].includes(raw))return'online';return'offline'}
 const onlineInstruments=instruments.filter(i=>instrumentState(i)==='online').length
 const instrumentErrors=instruments.filter(i=>instrumentState(i)==='error').length
 const ongoingExperiments=experiments.filter(e=>['running','paused'].includes((e.status||'').trim().toLowerCase().replace(/[- ]/g,'_')))
 const orderedOngoing=[...ongoingExperiments].sort((a,b)=>{const rank=(e:Experiment)=>(e.status||'').toLowerCase()==='running'?0:1;return rank(a)-rank(b)})
 async function control(id:string,action:'start'|'pause'|'resume'|'abort'){if(action==='abort'&&!window.confirm('Abort this experiment workflow permanently? Already-issued station tasks will continue running.'))return;setBusyAction(`${id}:${action}`);setNotice('');try{await api[action](id);setNotice(`Experiment ${id}: ${action} command accepted.`);await load()}catch(e){setNotice(e instanceof Error?e.message:'Action failed')}finally{setBusyAction('')}}
 async function createDemo(){setBusyAction('demo');setNotice('');try{const result=await api.setupDemo();setNotice(`${result.message} Experiment: ${result.experiment_id}`);await load()}catch(e){setNotice(e instanceof Error?e.message:'Demo setup failed')}finally{setBusyAction('')}}
 async function demoTaskAction(taskId:string,action:'confirm'|'complete'){setBusyAction(`${taskId}:${action}`);setNotice('');try{if(action==='confirm')await api.confirmDemoTask(taskId);else await api.completeDemoTask(taskId);setNotice(action==='confirm'?'Demo station confirmed sample loading.':'Demo station reported task completion.');await load()}catch(e){setNotice(e instanceof Error?e.message:'Demo action failed')}finally{setBusyAction('')}}
 async function importYaml(){if(!yamlFile)return;setBusyAction('import');setNotice('');try{const text=await yamlFile.text();await api.importExperiment(text);setYamlFile(null);setNotice('Experiment imported successfully.');await load()}catch(e){setNotice(e instanceof Error?e.message:'Import failed')}finally{setBusyAction('')}}

 return <div className="shell"><aside className={'sidebar '+(mobile?'open':'')}><div className="brand"><div className="mark"><Activity/></div><div><b>SDL Control Center</b><small>Laboratory operations</small></div></div><label>WORKSPACE</label><nav>{nav.map(([to,name,Icon])=><NavLink key={to} to={to} end={to==='/'} className={({isActive})=>isActive?'active':''}><Icon size={17}/>{name}</NavLink>)}</nav><div className="sidefoot">● <span>Control Center UI</span><small>v0.4.7</small></div></aside>
 <main><header><button className="mobile" onClick={()=>setMobile(!mobile)}><Menu/></button><div><small>SDL / Workspace</small><h1>{title}</h1></div><div className="topright"><span className="api-dot">● {error?'API unavailable':loading?'Connecting':'API connected'}</span><button onClick={()=>void load()} title="Refresh"><RefreshCw size={17}/></button><b className="avatar">PC</b></div></header>
 <section className="content">{loading?<div className="loading">Connecting to the SDL backend…</div>:<>{error&&<div className="error refresh-error"><AlertCircle/><div><b>Could not refresh live data</b><p>{error}</p></div><button onClick={()=>void load()}>Retry</button></div>}<Routes>
 <Route path="/" element={<><div className="intro"><div><h2>Laboratory overview</h2><p>Instrument health and live experiment workflows.</p></div><small>Updated {updated?.toLocaleTimeString()}</small></div><div className="instrument-summary"><Stat icon={<Boxes/>} label="Registered instruments" value={instruments.length} hint="Total registered"/><Stat icon={<CheckCircle2/>} label="Online instruments" value={onlineInstruments} hint="Healthy heartbeat"/><Stat icon={<AlertCircle/>} label="Instrument errors" value={instrumentErrors} hint="Fault or error status"/></div><div className="dashboard-section-heading"><div><h2>Ongoing experiments</h2><p>Live workflow progress for running and paused experiments.</p></div><Link to="/experiments">All experiments →</Link></div><div className="dashboard-experiment-stack">{orderedOngoing.length?orderedOngoing.map(e=><DashboardExperiment key={e.experiment_id} e={e} busyAction={busyAction} onControl={control}/>):<section className="panel ongoing-placeholder"><FlaskConical size={25}/><b>No ongoing experiments</b><span>Start an experiment to see its live workflow here.</span><Link to="/experiments">Go to experiments →</Link></section>}</div></>}/>
 <Route path="/experiments" element={<><div className="intro"><div><h2>Experiment orchestration</h2><p>Import the Campaign Manager YAML, then run and monitor its sequential workflow.</p></div><Pill v={`${experiments.length} experiments`}/></div>{notice&&<div className="notice action-notice"><AlertCircle/><div>{notice}</div></div>}<section className="panel import-panel"><h3><Upload size={15}/> Import experiment YAML</h3><p>The backend reads the existing experiment_setup.yaml schema. Enabled deposition, post-processing and characterization steps become sequential tasks.</p><div className="import-controls"><input type="file" accept=".yaml,.yml,text/yaml" onChange={e=>setYamlFile(e.target.files?.[0]||null)}/><button className="action primary" disabled={!yamlFile||busyAction==='import'} onClick={()=>void importYaml()}><Upload size={14}/> {busyAction==='import'?'Importing…':'Import experiment'}</button></div>{yamlFile&&<small>Selected: {yamlFile.name}</small>}<div className="demo-controls"><div><b>Test without laboratory hardware</b><small>Creates a simulated machine, instrument and two-step experiment. No real station is contacted.</small></div><button className="action" disabled={!!busyAction} onClick={()=>void createDemo()}><Cpu size={14}/> Create demo machine & experiment</button></div></section><div className="experiment-stack">{experiments.map(e=><ExperimentPanel key={e.experiment_id} e={e} busyAction={busyAction} onControl={control} onDemoTaskAction={demoTaskAction}/>)}{!experiments.length&&<div className="panel"><Empty>No experiments imported yet.</Empty></div>}</div></>}/>
 <Route path="/machines" element={<><div className="intro"><div><h2>Registered machines</h2><p>PC heartbeat status and last report time.</p></div><Pill v={`${machines.length} records`}/></div><section className="panel"><table><thead><tr><th>Name</th><th>Machine ID</th><th>Description / location</th><th>PC heartbeat</th><th>Last seen</th></tr></thead><tbody>{machines.map(m=><tr key={m.id}><td><b>{m.name}</b></td><td>{m.machine_id}</td><td>{m.location||m.description||'—'}</td><td><Pill v={status(m.status,m.is_online)}/></td><td>{heartbeat(m.last_heartbeat)}</td></tr>)}</tbody></table></section></>}/>
 <Route path="/instruments" element={<><div className="intro"><div><h2>Registered instruments</h2><p>Instrument heartbeat is independent of the host PC.</p></div><Pill v={`${instruments.length} records`}/></div><section className="panel"><table><thead><tr><th>Instrument</th><th>Type</th><th>Machine</th><th>Instrument heartbeat</th><th>Last seen</th></tr></thead><tbody>{instruments.map(i=><tr key={i.id}><td><b>{i.name}</b><small>{i.instrument_id}</small></td><td>{i.instrument_type||i.type||'—'}</td><td>{i.machine?.name||i.machine_name||'—'}</td><td><Pill v={status(i.status,i.is_alive)}/></td><td>{heartbeat(i.last_heartbeat)}</td></tr>)}</tbody></table></section></>}/>
 <Route path="/tasks" element={<><div className="intro"><div><h2>Tasks & queue</h2><p>Task status reported by independent stations.</p></div><Pill v={`${tasks.length} tasks`}/></div><section className="panel"><table><thead><tr><th>Task</th><th>Experiment</th><th>Station</th><th>Operation</th><th>Status</th><th>Created</th></tr></thead><tbody>{tasks.map(t=><tr key={t.task_id}><td><b>{t.task_id}</b><small>{t.name}</small></td><td>{t.experiment_id||'—'}</td><td>{t.machine_id||'—'}</td><td>{t.operation||'—'}</td><td><Pill v={t.status}/></td><td>{heartbeat(t.created_at)}</td></tr>)}</tbody></table>{!tasks.length&&<Empty>No tasks have been issued.</Empty>}</section></>}/>
 <Route path="*" element={<div className="panel placeholder"><Settings/><h2>{title}</h2><p>This section will be connected when its backend API is implemented.</p></div>}/>
 </Routes></>}</section><footer>SDL Control Center · File-based orchestration · Independent PC and instrument heartbeats · Refreshes every 5 seconds</footer></main></div>
}
