import type {Health,Instrument,Machine,Experiment,Task,PaginatedExperiments,Campaign,CampaignExperimentsPage,CampaignFolder,NomadManifestResponse,NomadServerHealth,SessionUser,ActiveLearningStatus} from './types'

async function request<T>(path:string,options:RequestInit={}):Promise<T>{
  let response:Response
  try {
    response=await fetch(path,{credentials:'same-origin',...options,headers:{Accept:'application/json','Content-Type':'application/json',...(options.headers||{})}})
  } catch {
    throw new Error('Cannot reach FastAPI. Check that the backend is running.')
  }
  if(response.status===401 && path!=='/api/v1/auth/login'){
    window.dispatchEvent(new Event('sdl:unauthorized'))
  }
  if(!response.ok){
    let message=await response.text()
    try {const parsed=JSON.parse(message);message=parsed.detail||message}catch{}
    throw new Error(`Backend returned ${response.status}: ${message}`)
  }
  return response.json() as Promise<T>
}

export const api={
  login:(username:string,password:string)=>request<{user:SessionUser}>('/api/v1/auth/login',{method:'POST',body:JSON.stringify({username,password})}),
  setupStatus:()=>request<{setup_required:boolean}>('/api/v1/auth/setup-status'),
  setup:(username:string,password:string,display_name?:string)=>request<{user:SessionUser}>('/api/v1/auth/setup',{method:'POST',body:JSON.stringify({username,password,display_name})}),
  currentUser:()=>request<{user:SessionUser}>('/api/v1/auth/me'),
  changePassword:(current_password:string,new_password:string)=>request<{message:string;user:SessionUser}>('/api/v1/auth/change-password',{method:'POST',body:JSON.stringify({current_password,new_password})}),
  logout:()=>request<{message:string}>('/api/v1/auth/logout',{method:'POST'}),
  health:()=>request<Health>('/api/v1/health'),
  activeLearningStatus:()=>request<ActiveLearningStatus>('/api/v1/active-learning/status'),
  activeLearningAction:(action:'start'|'pause'|'resume'|'stop')=>request<{message:string;pid?:number}>('/api/v1/active-learning/'+action,{method:'POST'}),
  nomadManifests:()=>request<NomadManifestResponse>('/api/v1/data/nomad-manifests'),
  nomadHealth:()=>request<NomadServerHealth>('/api/v1/data/nomad-health'),
  machines:()=>request<Machine[]>('/api/v1/machines'),
  instruments:()=>request<Instrument[]>('/api/v1/instruments'),
  experiments:(offset=0,limit=10)=>request<PaginatedExperiments>(`/api/v1/experiments?offset=${offset}&limit=${limit}`),
  campaigns:()=>request<Campaign[]>('/api/v1/campaigns'),
  campaignFolders:()=>request<CampaignFolder[]>('/api/v1/campaigns/folders'),
  campaignExperiments:(id:string,offset=0,limit=10)=>request<CampaignExperimentsPage>(`/api/v1/campaigns/${encodeURIComponent(id)}/experiments?offset=${offset}&limit=${limit}`),
  tasks:()=>request<Task[]>('/api/v1/tasks'),
  markTaskFailed:(taskId:string,note:string)=>request<{task_id:string;status:string;message:string}>(`/api/v1/tasks/${encodeURIComponent(taskId)}/mark-failed`,{method:'POST',body:JSON.stringify({instrument_checked:true,note})}),
  importCampaign:(campaign_folder:string,output_policy:'new_folder'|'replace_existing'='new_folder')=>request<Campaign>('/api/v1/campaigns/import',{method:'POST',body:JSON.stringify({campaign_folder,output_policy})}),
  campaignStart:(id:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/start`,{method:'POST'}),
  campaignPause:(id:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/pause`,{method:'POST'}),
  campaignResume:(id:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/resume`,{method:'POST'}),
  campaignStop:(id:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/stop`,{method:'POST'}),
  campaignReopen:(id:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/reopen`,{method:'POST'}),
  campaignRestart:async(id:string)=>{const reopened=await request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/reopen`,{method:'POST'});return reopened.status==='paused'?request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/resume`,{method:'POST'}):reopened},
  campaignReopenExperiment:(id:string,eid:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/experiments/${encodeURIComponent(eid)}/reopen`,{method:'POST'}),
  campaignOutputConflict:(id:string,eid:string,decision:'replace'|'stop')=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/experiments/${encodeURIComponent(eid)}/output-conflict`,{method:'POST',body:JSON.stringify({decision})}),
  campaignRetry:(id:string,eid:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/experiments/${encodeURIComponent(eid)}/retry`,{method:'POST'}),
  campaignSkip:(id:string,eid:string)=>request<Campaign>(`/api/v1/campaigns/${encodeURIComponent(id)}/experiments/${encodeURIComponent(eid)}/skip`,{method:'POST'}),
  importExperiment:(yaml_text:string)=>request<Experiment>('/api/v1/experiments/import',{method:'POST',body:JSON.stringify({yaml_text})}),
  start:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/start`,{method:'POST'}),
  pause:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/pause`,{method:'POST'}),
  resume:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/resume`,{method:'POST'}),
  stop:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/stop`,{method:'POST'}),
  reopen:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/reopen`,{method:'POST'}),
  retry:(id:string)=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/retry`,{method:'POST'}),
  experimentOutputConflict:(id:string,decision:'replace'|'stop')=>request<Experiment>(`/api/v1/experiments/${encodeURIComponent(id)}/output-conflict`,{method:'POST',body:JSON.stringify({decision})}),
  setupDemo:()=>request<{message:string;machine_id:string;instrument_id:string;experiment_id:string}>('/api/v1/demo/setup',{method:'POST'}),
  setupParallelDemoCampaign:()=>request<{message:string;campaign_id:string;experiment_ids:string[];instrument_ids:string[];parallel_task_count:number;waiting_experiment_id:string}>('/api/v1/demo/campaign',{method:'POST'}),
  confirmDemoTask:(id:string)=>request<{message:string}>(`/api/v1/demo/tasks/${encodeURIComponent(id)}/confirm`,{method:'POST'}),
  completeDemoTask:(id:string)=>request<{message:string}>(`/api/v1/demo/tasks/${encodeURIComponent(id)}/complete`,{method:'POST'})
}
