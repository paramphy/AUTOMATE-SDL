export type Machine = {id:number;machine_id:string;name:string;hostname?:string|null;description?:string|null;location?:string|null;status?:string|null;is_online?:boolean|null;last_heartbeat?:string|null;instruments?:{id:number;instrument_id?:string|null;name:string;status?:string|null;is_alive?:boolean|null;last_heartbeat?:string|null}[]}
export type Instrument = {id:number;instrument_id?:string|null;name:string;instrument_type?:string|null;type?:string|null;status?:string|null;is_alive?:boolean|null;last_heartbeat?:string|null;heartbeat_message?:string|null;machine_id?:number|null;machine_name?:string|null;machine?:{id:number;name:string}|null}
export type Task = {id:number;task_id:string;experiment_id:string|null;step_id:string|null;name:string;operation:string|null;status:string;machine_id:string|null;machine_name:string|null;instrument_id?:string|null;destination:string|null;output_files?:string[]|null;error?:string|null;output_conflict?:boolean;created_at?:string|null;started_at?:string|null;completed_at?:string|null}
export type PlannedStep = {step_id:string;name:string;operation:string;machine_id:string}
export type Experiment = {id:number;experiment_id:string;source_experiment_id?:string|null;campaign_id?:string|null;campaign_order?:number|null;name:string;status:string;control_command:string;current_step_index:number;created_at?:string|null;planned_steps?:PlannedStep[];tasks:Task[]}
export type PaginatedExperiments = {total:number;offset:number;limit:number;experiments:Experiment[]}
export type CampaignExperiment = {experiment_id:string;source_experiment_id?:string|null;name:string;status:string;campaign_order:number}
export type CampaignFailure = {experiment_id:string;source_experiment_id?:string|null;experiment_name?:string|null;task_id:string;step_id?:string|null;task_name:string;error?:string|null;kind?:'task_failure'|'output_conflict';destination?:string|null;status:string}
export type Campaign = {
  id:number;campaign_id:string;source_campaign_id?:string|null;run_number?:number;name:string;description?:string|null;status:string;
  current_experiment_id?:string|null;current_experiment?:CampaignExperiment|null;current_experiment_detail?:Experiment|null;
  failure_policy:string;stop_reason?:string|null;created_at?:string|null;
  counts:{total:number;completed:number;running:number;failed:number;skipped:number;stopped?:number;remaining:number};
  upcoming_experiments?:CampaignExperiment[];current_failure?:CampaignFailure|null;
}
export type CampaignExperimentsPage = {total:number;offset:number;limit:number;experiments:CampaignExperiment[]}
export type CampaignFolder = {folder_name:string;campaign_id:string;campaign_name:string;is_imported:boolean;imported_runs:number}
export type Health = {status:string;timestamp?:string}

export type DataCampaign = {
  id: number
  campaign_id: string
  source_campaign_id: string
  run_number: number
  name: string
  status: string
  created_at?: string | null
  experiment_count: number
  completed_count: number
}
export type DataExperiment = {
  id: number
  experiment_id: string
  source_experiment_id?: string | null
  name: string
  status: string
  created_at?: string | null
  data_path?: string | null
  sample_id?: string | null
  sample_name?: string | null
  elements: string[]
  stoichiometry: Record<string, number | string | null>
  campaign_id?: string | null
  source_campaign_id?: string | null
  campaign_name?: string | null
  run_number?: number | null
  campaign_order?: number | null
}
export type DataOverview = {
  summary: {
    campaigns: number
    experiments: number
    completed: number
    running: number
    needs_attention: number
  }
  campaigns: DataCampaign[]
  experiments: {
    total: number
    offset: number
    limit: number
    items: DataExperiment[]
  }
}
export type NomadHealth = {
  status: string
  configured: boolean
  api_url: string | null
  check_url: string | null
  message: string
  http_status: number | null
  latency_ms: number | null
  checked_at: string
}
