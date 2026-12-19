import type {Health,Instrument,Machine,Experiment,Task} from './types'
async function request<T>(path:string,options:RequestInit={}):Promise<T>{
  let response:Response
  try {response=await fetch(path,{...options,headers:{Accept:'application/json','Content-Type':'application/json',...(options.headers||{})}})}
  catch {throw new Error('Cannot reach FastAPI. Check that the backend is running.')}
  if(!response.ok){let message=await response.text();try{const parsed=JSON.parse(message);message=parsed.detail||message}catch{};throw new Error(`Backend returned ${response.status}: ${message}`)}
  return response.json() as Promise<T>
}
export const api={
  health:()=>request<Health>('/api/v1/health'),
  machines:()=>request<Machine[]>('/api/v1/machines'),
  instruments:()=>request<Instrument[]>('/api/v1/instruments'),
  experiments:()=>request<Experiment[]>('/api/v1/experiments'),
  tasks:()=>request<Task[]>('/api/v1/tasks'),
  importExperiment:(yaml_text:string)=>request<Experiment>('/api/v1/experiments/import',{method:'POST',body:JSON.stringify({yaml_text})}),
  start:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/start`,{method:'POST'}),
  pause:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/pause`,{method:'POST'}),
  resume:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/resume`,{method:'POST'}),
  abort:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/abort`,{method:'POST'}),
  setupDemo:()=>request<{message:string;machine_id:string;instrument_id:string;experiment_id:string}>('/api/v1/demo/setup',{method:'POST'}),
  confirmDemoTask:(id:string)=>request<{message:string}>(`/api/v1/demo/tasks/${encodeURIComponent(id)}/confirm`,{method:'POST'}),
  completeDemoTask:(id:string)=>request<{message:string}>(`/api/v1/demo/tasks/${encodeURIComponent(id)}/complete`,{method:'POST'})
}
