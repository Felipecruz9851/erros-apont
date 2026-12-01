export type ExecutionStage =
  | 'IDLE'
  | 'AUTHENTICATING'
  | 'EXTRACTING'
  | 'TREATING'
  | 'CALCULATING'
  | 'SERIALIZING'
  | 'COMPLETED'
  | 'FAILED';

export type StatusDivergencia =
  | 'SALDO_INSUFICIENTE'
  | 'SALDO_ZERADO_NO_LOCAL'
  | 'ITEM_SEM_CADASTRO_ESTOQUE'
  | 'OK';

export type Severidade = 'ALTA' | 'MEDIA' | 'OK';

export interface ErroApontamento {
  id: string;
  fabrica: string;
  op: string;
  data_abertura?: string;
  data_entrega?: string;
  prioridade_fila: number;
  produto_op?: string;
  local_producao: string;
  codigo_componente: string;
  descricao_componente: string;
  tipo_componente?: string;
  baixa_automatica: boolean;
  qtd_necessaria: number;
  saldo_inicial_local: number;
  saldo_remanescente: number;
  deficit_saldo: number;
  status_divergencia: StatusDivergencia;
  severidade: Severidade;
}

export interface StagesProgress {
  auth: string;
  extraction: string;
  treatment: string;
  calculation: string;
  serialization: string;
  presentation: string;
}

export interface StatusResponse {
  execution_id: string;
  stage: ExecutionStage;
  progress_pct: number;
  stages: StagesProgress;
  tasks_completed: number;
  tasks_total: number;
  elapsed_seconds: number;
  error_message?: string | null;
}

export interface SummaryMetrics {
  total_ops_analisadas: number;
  total_componentes_baixa_auto: number;
  total_erros_apontamento: number;
  total_ops_com_erro: number;
  taxa_conformidade_pct: number;
  dias_uteis?: number;
  data_referencia?: string;
  distribuicao_por_fabrica: Record<string, { total_erros: number; ops_com_erro: number; deficit_total: number }>;
  tempo_processamento_segundos: number;
}

export interface PaginationInfo {
  total: number;
  limit: number;
  offset: number;
}

export interface ResultsResponse {
  execution_id: string;
  summary: SummaryMetrics;
  pagination: PaginationInfo;
  records: ErroApontamento[];
}

export interface StartPipelinePayload {
  username: string;
  password: string;
  data_inicio?: string;
  data_fim: string;
  dias_uteis?: number;
  fabricas?: string[];
  debug?: boolean;
}

export interface Contact {
  id: string;
  nome: string;
  email: string;
  locais: string[];
  created_at: string;
  updated_at: string;
}

export interface ContactSummary {
  contact_id: string;
  nome: string;
  email: string;
  locais: string[];
  total_erros: number;
  ops_com_erro: number;
}

export interface EmailPreviewData {
  contact_id: string;
  contact_name: string;
  email: string;
  locais: string[];
  dias_uteis: number;
  data_ref: string;
  total_erros: number;
  subject: string;
  text_body: string;
  html_body: string;
  records: ErroApontamento[];
}

export interface EmailSendItemResult {
  contact_id: string;
  contact_name: string;
  email: string;
  locais: string[];
  total_erros: number;
  status: string;
  message: string;
  saved_to_sent?: boolean;
  sent_folder?: string | null;
  sent_copy_status?: string | null;
}

export interface EmailSendPayload {
  execution_id?: string;
  contact_ids?: string[];
  send_all_with_errors?: boolean;
  tipo_filtro?: 'TODOS' | 'C' | 'P';
  selected_record_ids?: string[];
  selected_records?: any[];
  target_email?: string;
  target_name?: string;
}

export interface EmailSendResponse {
  execution_id: string;
  dias_uteis: number;
  data_ref: string;
  total_processed: number;
  total_sent: number;
  total_saved_to_sent?: number;
  results: EmailSendItemResult[];
}

export interface EmailSummaryResponse {
  execution_id: string;
  dias_uteis: number;
  data_ref: string;
  has_results: boolean;
  contacts: ContactSummary[];
}

export interface ImapConfig {
  save_copy_to_sent: boolean;
  imap_host: string;
  resolved_imap_host?: string;
  imap_port: number;
  imap_use_ssl: boolean;
  imap_sent_folder: string;
}

export interface SchedulerJob {
  id: string;
  nome: string;
  enabled: boolean;
  horario: string;
  dias_semana: number[];
  pular_feriados: boolean;
  dias_uteis: number;
  tipo_filtro: 'TODOS' | 'P' | 'C';
  send_all_contacts: boolean;
  contact_ids: string[];
  only_with_errors: boolean;
  fabricas?: string[] | null;
  last_triggered_slot?: string | null;
  last_run_at?: string | null;
  last_run_status?: string | null;
  next_run_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SchedulerJobPayload {
  nome: string;
  enabled: boolean;
  horario: string;
  dias_semana: number[];
  pular_feriados: boolean;
  dias_uteis: number;
  tipo_filtro: 'TODOS' | 'P' | 'C';
  send_all_contacts: boolean;
  contact_ids: string[];
  only_with_errors: boolean;
  fabricas?: string[] | null;
}

export interface SchedulerActiveRun {
  run_id: string;
  job_id: string;
  job_name: string;
  trigger: string;
  stage: string;
  execution_id?: string | null;
  started_at: string;
}

export interface SchedulerStatusResponse {
  scheduler_running: boolean;
  enabled: boolean;
  server_time: string;
  has_intranet_credentials: boolean;
  intranet_username: string;
  smtp_configured: boolean;
  smtp_host: string;
  smtp_from: string;
  smtp_user: string;
  imap: ImapConfig;
  active_run?: SchedulerActiveRun | null;
  jobs: SchedulerJob[];
}

export interface SchedulerConfigUpdatePayload {
  enabled?: boolean;
  intranet_username?: string;
  intranet_password?: string;
  clear_credentials?: boolean;
  imap?: Partial<ImapConfig>;
}

export interface SchedulerHistoryEntry {
  run_id: string;
  job_id: string;
  job_name: string;
  trigger: string;
  started_at: string;
  finished_at: string;
  duration_seconds: number;
  status: string;
  execution_id?: string | null;
  data_ref: string;
  dias_uteis: number;
  total_erros_encontrados: number;
  total_contacts_processed: number;
  total_emails_sent: number;
  total_saved_to_sent: number;
  error_message?: string | null;
  results: EmailSendItemResult[];
}

export interface IntranetTestResponse {
  ok: boolean;
  username: string;
  message: string;
}

export interface ImapTestResponse {
  ok: boolean;
  host: string;
  port: number;
  user: string;
  detected_sent_folder?: string | null;
  available_folders: string[];
  message: string;
}
