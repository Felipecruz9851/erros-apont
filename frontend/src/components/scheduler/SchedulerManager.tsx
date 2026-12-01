import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Edit2,
  Eye,
  EyeOff,
  FolderCheck,
  History,
  KeyRound,
  Mail,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react';
import { contactsApi, schedulerApi } from '../../services/api';
import {
  Contact,
  ImapTestResponse,
  IntranetTestResponse,
  SchedulerHistoryEntry,
  SchedulerJob,
  SchedulerJobPayload,
  SchedulerStatusResponse,
} from '../../types';

const WEEKDAYS: Array<{ value: number; short: string; full: string }> = [
  { value: 0, short: 'Seg', full: 'Segunda-feira' },
  { value: 1, short: 'Ter', full: 'Terça-feira' },
  { value: 2, short: 'Qua', full: 'Quarta-feira' },
  { value: 3, short: 'Qui', full: 'Quinta-feira' },
  { value: 4, short: 'Sex', full: 'Sexta-feira' },
  { value: 5, short: 'Sáb', full: 'Sábado' },
  { value: 6, short: 'Dom', full: 'Domingo' },
];

const EMPTY_JOB_FORM: SchedulerJobPayload = {
  nome: '',
  enabled: true,
  horario: '07:30',
  dias_semana: [0, 1, 2, 3, 4],
  pular_feriados: true,
  dias_uteis: 3,
  tipo_filtro: 'TODOS',
  send_all_contacts: true,
  contact_ids: [],
  only_with_errors: true,
};

export const SchedulerManager: React.FC = () => {
  const [statusData, setStatusData] = useState<SchedulerStatusResponse | null>(null);
  const [history, setHistory] = useState<SchedulerHistoryEntry[]>([]);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [bannerStatus, setBannerStatus] = useState<string | null>(null);

  // Formulário de Credenciais Intranet
  const [intranetUser, setIntranetUser] = useState<string>('');
  const [intranetPass, setIntranetPass] = useState<string>('');
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [savingCreds, setSavingCreds] = useState<boolean>(false);
  const [testingCreds, setTestingCreds] = useState<boolean>(false);
  const [credsFeedback, setCredsFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [intranetTestResult, setIntranetTestResult] = useState<IntranetTestResponse | null>(null);

  // Formulário IMAP (Pasta Enviados)
  const [saveCopyToSent, setSaveCopyToSent] = useState<boolean>(true);
  const [imapHost, setImapHost] = useState<string>('');
  const [imapPort, setImapPort] = useState<number>(993);
  const [imapUseSsl, setImapUseSsl] = useState<boolean>(true);
  const [imapSentFolder, setImapSentFolder] = useState<string>('');
  const [savingImap, setSavingImap] = useState<boolean>(false);
  const [testingImap, setTestingImap] = useState<boolean>(false);
  const [imapFeedback, setImapFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [imapTestResult, setImapTestResult] = useState<ImapTestResponse | null>(null);

  // Modal Criar / Editar Agendamento
  const [isModalOpen, setIsModalOpen] = useState<boolean>(false);
  const [editingJob, setEditingJob] = useState<SchedulerJob | null>(null);
  const [jobForm, setJobForm] = useState<SchedulerJobPayload>(EMPTY_JOB_FORM);
  const [contactSearch, setContactSearch] = useState<string>('');
  const [savingJob, setSavingJob] = useState<boolean>(false);
  const [jobFormError, setJobFormError] = useState<string | null>(null);

  // Histórico expansível
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);

  const loadAll = async (silent = false) => {
    if (!silent) setIsLoading(true);
    setPageError(null);
    try {
      const [statusRes, histRes, contactsRes] = await Promise.all([
        schedulerApi.getStatus(),
        schedulerApi.getHistory(30),
        contactsApi.list(),
      ]);
      setStatusData(statusRes);
      setHistory(histRes);
      setContacts(contactsRes);

      if (!silent) {
        setIntranetUser(statusRes.intranet_username || '');
        setSaveCopyToSent(statusRes.imap.save_copy_to_sent);
        setImapHost(statusRes.imap.imap_host || '');
        setImapPort(statusRes.imap.imap_port || 993);
        setImapUseSsl(statusRes.imap.imap_use_ssl);
        setImapSentFolder(statusRes.imap.imap_sent_folder || '');
      }
    } catch (err: any) {
      setPageError(err?.response?.data?.detail || 'Erro ao carregar informações do agendador.');
    } finally {
      if (!silent) setIsLoading(false);
    }
  };

  useEffect(() => {
    loadAll(false);
  }, []);

  // Polling automático enquanto houver execução em andamento
  useEffect(() => {
    if (!statusData?.active_run) return;
    const timer = window.setInterval(() => {
      loadAll(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [statusData?.active_run?.run_id]);

  const contactsById = useMemo(() => {
    const map: Record<string, Contact> = {};
    contacts.forEach((c) => {
      map[c.id] = c;
    });
    return map;
  }, [contacts]);

  const filteredModalContacts = useMemo(() => {
    if (!contactSearch.trim()) return contacts;
    const term = contactSearch.toLowerCase();
    return contacts.filter(
      (c) =>
        c.nome.toLowerCase().includes(term) ||
        c.email.toLowerCase().includes(term) ||
        c.locais.some((l) => l.toLowerCase().includes(term))
    );
  }, [contacts, contactSearch]);

  // ------------------------------------------------------------------
  // Handlers de Configuração Global, Credenciais e IMAP
  // ------------------------------------------------------------------
  const handleToggleMaster = async () => {
    if (!statusData) return;
    try {
      const updated = await schedulerApi.updateConfig({ enabled: !statusData.enabled });
      setStatusData(updated);
      setBannerStatus(
        updated.enabled
          ? 'Agendador automático ativado.'
          : 'Agendador automático pausado.'
      );
    } catch (err: any) {
      setPageError(err?.response?.data?.detail || 'Falha ao alternar estado do agendador.');
    }
  };

  const handleSaveCredentials = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!intranetUser.trim()) {
      setCredsFeedback({ ok: false, text: 'Informe o usuário de acesso à intranet.' });
      return;
    }
    if (!statusData?.has_intranet_credentials && !intranetPass) {
      setCredsFeedback({ ok: false, text: 'Informe a senha de acesso à intranet.' });
      return;
    }

    setSavingCreds(true);
    setCredsFeedback(null);
    try {
      const updated = await schedulerApi.updateConfig({
        intranet_username: intranetUser.trim(),
        intranet_password: intranetPass || undefined,
      });
      setStatusData(updated);
      setIntranetPass('');
      setCredsFeedback({
        ok: true,
        text: 'Credenciais da intranet salvas e criptografadas no servidor.',
      });
    } catch (err: any) {
      setCredsFeedback({
        ok: false,
        text: err?.response?.data?.detail || 'Erro ao salvar credenciais.',
      });
    } finally {
      setSavingCreds(false);
    }
  };

  const handleClearCredentials = async () => {
    if (!window.confirm('Deseja remover as credenciais da intranet armazenadas no agendador?')) {
      return;
    }
    setSavingCreds(true);
    setCredsFeedback(null);
    try {
      const updated = await schedulerApi.updateConfig({ clear_credentials: true });
      setStatusData(updated);
      setIntranetUser('');
      setIntranetPass('');
      setIntranetTestResult(null);
      setCredsFeedback({ ok: true, text: 'Credenciais removidas.' });
    } catch (err: any) {
      setCredsFeedback({
        ok: false,
        text: err?.response?.data?.detail || 'Erro ao remover credenciais.',
      });
    } finally {
      setSavingCreds(false);
    }
  };

  const handleTestIntranet = async () => {
    setTestingCreds(true);
    setIntranetTestResult(null);
    try {
      const res = await schedulerApi.testIntranet({
        username: intranetUser.trim() || undefined,
        password: intranetPass || undefined,
      });
      setIntranetTestResult(res);
    } catch (err: any) {
      setIntranetTestResult({
        ok: false,
        username: intranetUser,
        message: err?.response?.data?.detail || 'Falha ao testar login na intranet.',
      });
    } finally {
      setTestingCreds(false);
    }
  };

  const handleSaveImap = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingImap(true);
    setImapFeedback(null);
    try {
      const updated = await schedulerApi.updateConfig({
        imap: {
          save_copy_to_sent: saveCopyToSent,
          imap_host: imapHost.trim(),
          imap_port: Number(imapPort) || 993,
          imap_use_ssl: imapUseSsl,
          imap_sent_folder: imapSentFolder.trim(),
        },
      });
      setStatusData(updated);
      setImapFeedback({
        ok: true,
        text: 'Configurações IMAP de cópia na pasta Enviados salvas.',
      });
    } catch (err: any) {
      setImapFeedback({
        ok: false,
        text: err?.response?.data?.detail || 'Erro ao salvar configuração IMAP.',
      });
    } finally {
      setSavingImap(false);
    }
  };

  const handleTestImap = async () => {
    setTestingImap(true);
    setImapTestResult(null);
    try {
      const res = await schedulerApi.testImap({
        save_copy_to_sent: saveCopyToSent,
        imap_host: imapHost.trim(),
        imap_port: Number(imapPort) || 993,
        imap_use_ssl: imapUseSsl,
        imap_sent_folder: imapSentFolder.trim(),
      });
      setImapTestResult(res);
    } catch (err: any) {
      setImapTestResult({
        ok: false,
        host: imapHost,
        port: Number(imapPort) || 993,
        user: statusData?.smtp_user || '',
        available_folders: [],
        message: err?.response?.data?.detail || 'Erro ao testar conexão IMAP.',
      });
    } finally {
      setTestingImap(false);
    }
  };

  // ------------------------------------------------------------------
  // Handlers de Agendamentos (Jobs)
  // ------------------------------------------------------------------
  const openCreateModal = () => {
    setEditingJob(null);
    setJobForm({ ...EMPTY_JOB_FORM });
    setContactSearch('');
    setJobFormError(null);
    setIsModalOpen(true);
  };

  const openEditModal = (job: SchedulerJob) => {
    setEditingJob(job);
    setJobForm({
      nome: job.nome,
      enabled: job.enabled,
      horario: job.horario,
      dias_semana: [...job.dias_semana],
      pular_feriados: job.pular_feriados,
      dias_uteis: job.dias_uteis,
      tipo_filtro: job.tipo_filtro,
      send_all_contacts: job.send_all_contacts,
      contact_ids: [...job.contact_ids],
      only_with_errors: job.only_with_errors,
    });
    setContactSearch('');
    setJobFormError(null);
    setIsModalOpen(true);
  };

  const toggleWeekday = (day: number) => {
    setJobForm((prev) => {
      const exists = prev.dias_semana.includes(day);
      const next = exists
        ? prev.dias_semana.filter((d) => d !== day)
        : [...prev.dias_semana, day].sort((a, b) => a - b);
      return { ...prev, dias_semana: next };
    });
  };

  const toggleJobContact = (cid: string) => {
    setJobForm((prev) => {
      const exists = prev.contact_ids.includes(cid);
      const next = exists
        ? prev.contact_ids.filter((id) => id !== cid)
        : [...prev.contact_ids, cid];
      return { ...prev, contact_ids: next };
    });
  };

  const handleSaveJob = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!jobForm.nome.trim()) {
      setJobFormError('Informe um nome para o agendamento.');
      return;
    }
    if (jobForm.dias_semana.length === 0) {
      setJobFormError('Selecione pelo menos um dia da semana.');
      return;
    }
    if (!jobForm.send_all_contacts && jobForm.contact_ids.length === 0) {
      setJobFormError('Selecione pelo menos um destinatário ou marque "Todos os contatos cadastrados".');
      return;
    }

    setSavingJob(true);
    setJobFormError(null);
    try {
      if (editingJob) {
        await schedulerApi.updateJob(editingJob.id, jobForm);
        setBannerStatus(`Agendamento "${jobForm.nome}" atualizado.`);
      } else {
        await schedulerApi.createJob(jobForm);
        setBannerStatus(`Agendamento "${jobForm.nome}" criado.`);
      }
      setIsModalOpen(false);
      await loadAll(true);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setJobFormError(typeof detail === 'string' ? detail : 'Erro ao salvar agendamento.');
    } finally {
      setSavingJob(false);
    }
  };

  const handleToggleJob = async (job: SchedulerJob) => {
    try {
      await schedulerApi.toggleJob(job.id, !job.enabled);
      await loadAll(true);
    } catch (err: any) {
      setPageError(err?.response?.data?.detail || 'Erro ao alterar status do agendamento.');
    }
  };

  const handleDeleteJob = async (job: SchedulerJob) => {
    if (!window.confirm(`Excluir o agendamento "${job.nome}" (${job.horario})?`)) {
      return;
    }
    try {
      await schedulerApi.deleteJob(job.id);
      setBannerStatus(`Agendamento "${job.nome}" removido.`);
      await loadAll(true);
    } catch (err: any) {
      setPageError(err?.response?.data?.detail || 'Erro ao excluir agendamento.');
    }
  };

  const handleRunNow = async (job: SchedulerJob) => {
    try {
      const res = await schedulerApi.runJobNow(job.id);
      setBannerStatus(res.message);
      await loadAll(true);
    } catch (err: any) {
      setPageError(err?.response?.data?.detail || 'Não foi possível iniciar a execução agora.');
    }
  };

  const formatWeekdays = (days: number[]) => {
    if (days.length === 7) return 'Todos os dias';
    if (days.length === 5 && [0, 1, 2, 3, 4].every((d) => days.includes(d))) {
      return 'Seg a Sex';
    }
    return days
      .map((d) => WEEKDAYS.find((w) => w.value === d)?.short || String(d))
      .join(', ');
  };

  return (
    <div className="space-y-6">
      {/* Banner Principal */}
      <div className="bg-lider-card border border-lider-border rounded-md p-6 shadow-subtle flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="text-xs uppercase tracking-widest text-lider-wood font-medium flex items-center space-x-1.5">
              <Clock className="w-3.5 h-3.5" />
              <span>Automação Contínua em Servidor</span>
            </span>
            {statusData?.scheduler_running && (
              <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-xs text-[10px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                <span>Servidor Online</span>
              </span>
            )}
          </div>
          <h2 className="text-xl font-semibold text-lider-primary tracking-tight mt-1">
            Agendador de Extração &amp; Envio de E-mails
          </h2>
          <p className="text-xs text-lider-secondary mt-1">
            Enquanto o servidor estiver online, extrai os dados da intranet no horário programado, dispara os alertas por e-mail e salva cópia em Enviados.
            {statusData?.server_time && (
              <span className="ml-2 font-mono text-[11px] text-lider-tertiary">
                Hora do servidor: {statusData.server_time}
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label
            htmlFor="master-scheduler-toggle"
            className="inline-flex items-center space-x-2 px-3 py-2 border border-lider-border rounded-sm bg-lider-canvas text-xs font-medium text-lider-primary cursor-pointer"
          >
            <input
              id="master-scheduler-toggle"
              name="master_enabled"
              type="checkbox"
              checked={!!statusData?.enabled}
              onChange={handleToggleMaster}
              className="accent-[#C49A45] w-4 h-4 cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood"
            />
            <span>{statusData?.enabled ? 'Agendador Ativo' : 'Agendador Pausado'}</span>
          </label>

          <button
            type="button"
            onClick={() => loadAll(false)}
            disabled={isLoading}
            className="inline-flex items-center space-x-1.5 px-3 py-2 text-xs font-medium border border-lider-border rounded-sm bg-lider-canvas hover:bg-lider-card text-lider-primary transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 text-lider-wood ${isLoading ? 'animate-spin' : ''}`} />
            <span>Atualizar</span>
          </button>

          <button
            type="button"
            onClick={openCreateModal}
            className="inline-flex items-center space-x-1.5 px-4 py-2 bg-lider-primary text-white text-xs font-medium rounded-sm hover:bg-[#2A2A2A] active:bg-black transition-all shadow-subtle"
          >
            <Plus className="w-3.5 h-3.5 text-lider-wood" />
            <span>Novo Agendamento</span>
          </button>
        </div>
      </div>

      {/* Avisos Dinâmicos */}
      <div role="status" aria-live="polite" className="space-y-2">
        {bannerStatus && (
          <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs rounded-sm flex items-center justify-between">
            <div className="flex items-center space-x-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 flex-shrink-0" />
              <span>{bannerStatus}</span>
            </div>
            <button
              type="button"
              onClick={() => setBannerStatus(null)}
              aria-label="Fechar aviso"
              className="text-emerald-700 hover:text-emerald-900"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {pageError && (
          <div className="p-3 bg-lider-dangerLight border border-lider-danger/20 text-lider-danger text-xs rounded-sm flex items-center space-x-2">
            <AlertTriangle className="w-4 h-4 flex-shrink-0" />
            <span>{pageError}</span>
          </div>
        )}

        {statusData && !statusData.has_intranet_credentials && (
          <div className="p-4 bg-amber-50 border border-amber-200 text-amber-900 rounded-md text-xs flex items-center space-x-2.5">
            <AlertTriangle className="w-4 h-4 text-amber-600 flex-shrink-0" />
            <span>
              Nenhuma credencial da intranet cadastrada no agendador. Cadastre usuário e senha abaixo para permitir o carregamento automático dos dados.
            </span>
          </div>
        )}

        {statusData?.active_run && (
          <div className="p-4 bg-blue-50 border border-blue-200 text-blue-900 rounded-md text-xs flex items-center justify-between">
            <div className="flex items-center space-x-3">
              <div className="w-4 h-4 border-2 border-blue-600 border-t-transparent rounded-full animate-spin flex-shrink-0" />
              <div>
                <span className="font-semibold">Execução em andamento: </span>
                <span>{statusData.active_run.job_name}</span>
                <span className="ml-2 font-mono text-[11px] bg-white/80 px-1.5 py-0.5 rounded border border-blue-200">
                  {statusData.active_run.stage}
                </span>
              </div>
            </div>
            <span className="text-[11px] font-mono text-blue-700">
              {statusData.active_run.execution_id || statusData.active_run.run_id}
            </span>
          </div>
        )}
      </div>

      {/* Grid: Credenciais da Intranet & Cópia na Pasta Enviados (IMAP) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Card Esquerdo: Credenciais da Intranet */}
        <section className="bg-lider-card border border-lider-border rounded-md p-6 shadow-subtle flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-lider-divider pb-3 mb-4">
              <div className="flex items-center space-x-2">
                <KeyRound className="w-4 h-4 text-lider-wood" />
                <h3 id="intranet-creds-heading" className="text-sm font-semibold text-lider-primary">
                  Credenciais de Acesso à Intranet
                </h3>
              </div>
              {statusData?.has_intranet_credentials ? (
                <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-xs text-[10px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200">
                  <ShieldCheck className="w-3 h-3" />
                  <span>Cadastradas (Criptografadas)</span>
                </span>
              ) : (
                <span className="inline-flex items-center px-2 py-0.5 rounded-xs text-[10px] font-medium bg-amber-50 text-amber-800 border border-amber-200">
                  Não configuradas
                </span>
              )}
            </div>

            <form
              aria-labelledby="intranet-creds-heading"
              onSubmit={handleSaveCredentials}
              method="POST"
              className="space-y-4"
            >
              <div>
                <label htmlFor="scheduler-intranet-user" className="block text-xs font-medium text-lider-secondary mb-1">
                  Usuário da Intranet <span aria-hidden="true">*</span>
                </label>
                <input
                  id="scheduler-intranet-user"
                  name="intranet_username"
                  type="text"
                  required
                  autoComplete="username"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={intranetUser}
                  onChange={(e) => {
                    setIntranetUser(e.target.value);
                    setCredsFeedback(null);
                  }}
                  placeholder="Ex: felipe.cruz"
                  className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary"
                />
              </div>

              <div>
                <label htmlFor="scheduler-intranet-pass" className="block text-xs font-medium text-lider-secondary mb-1">
                  Senha da Intranet {statusData?.has_intranet_credentials ? '(deixe em branco para manter a atual)' : '*'}
                </label>
                <div className="relative flex items-center">
                  <input
                    id="scheduler-intranet-pass"
                    name="intranet_password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    required={!statusData?.has_intranet_credentials}
                    value={intranetPass}
                    onChange={(e) => {
                      setIntranetPass(e.target.value);
                      setCredsFeedback(null);
                    }}
                    placeholder={statusData?.has_intranet_credentials ? '•••••••• (senha salva)' : 'Informe a senha'}
                    className="w-full pl-3 pr-10 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary"
                  />
                  <button
                    type="button"
                    aria-pressed={showPassword}
                    aria-label={showPassword ? 'Ocultar senha da intranet' : 'Mostrar senha da intranet'}
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute right-2 p-1 text-lider-tertiary hover:text-lider-primary rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood"
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
                <p className="text-[11px] text-lider-tertiary mt-1">
                  Armazenada criptografada em repouso (AES-256-GCM) no servidor para uso exclusivo das execuções agendadas.
                </p>
              </div>

              {credsFeedback && (
                <div
                  role="status"
                  className={`p-2.5 rounded-sm text-xs border ${
                    credsFeedback.ok
                      ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                      : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                  }`}
                >
                  {credsFeedback.text}
                </div>
              )}

              {intranetTestResult && (
                <div
                  role="status"
                  className={`p-2.5 rounded-sm text-xs border ${
                    intranetTestResult.ok
                      ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                      : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                  }`}
                >
                  {intranetTestResult.message}
                </div>
              )}

              <div className="pt-2 flex flex-wrap items-center justify-between gap-2 border-t border-lider-divider">
                <div className="flex items-center space-x-2">
                  <button
                    type="button"
                    onClick={handleTestIntranet}
                    disabled={testingCreds}
                    className="inline-flex items-center space-x-1.5 px-3 py-1.5 text-xs font-medium border border-lider-border rounded-sm bg-lider-canvas hover:bg-lider-card text-lider-primary transition-colors disabled:opacity-50"
                  >
                    <Server className="w-3.5 h-3.5 text-lider-wood" />
                    <span>{testingCreds ? 'Testando...' : 'Testar Login Intranet'}</span>
                  </button>

                  {statusData?.has_intranet_credentials && (
                    <button
                      type="button"
                      onClick={handleClearCredentials}
                      disabled={savingCreds}
                      className="inline-flex items-center space-x-1 px-2.5 py-1.5 text-xs text-lider-danger hover:bg-lider-dangerLight rounded-sm transition-colors"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>Limpar</span>
                    </button>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={savingCreds}
                  className="inline-flex items-center space-x-1.5 px-4 py-1.5 bg-lider-primary text-white text-xs font-medium rounded-sm hover:bg-[#2A2A2A] transition-colors disabled:opacity-50"
                >
                  <span>{savingCreds ? 'Salvando...' : 'Salvar Credenciais'}</span>
                </button>
              </div>
            </form>
          </div>
        </section>

        {/* Card Direito: Cópia na Pasta Enviados (IMAP) */}
        <section className="bg-lider-card border border-lider-border rounded-md p-6 shadow-subtle flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-lider-divider pb-3 mb-4">
              <div className="flex items-center space-x-2">
                <FolderCheck className="w-4 h-4 text-lider-wood" />
                <h3 id="imap-config-heading" className="text-sm font-semibold text-lider-primary">
                  Cópia na Pasta &ldquo;Enviados&rdquo; (IMAP)
                </h3>
              </div>
              <span
                className={`inline-flex items-center px-2 py-0.5 rounded-xs text-[10px] font-medium border ${
                  statusData?.smtp_configured
                    ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                    : 'bg-blue-50 text-blue-800 border-blue-200'
                }`}
              >
                {statusData?.smtp_configured
                  ? `SMTP: ${statusData.smtp_from}`
                  : 'SMTP em Modo Simulação'}
              </span>
            </div>

            <form
              aria-labelledby="imap-config-heading"
              onSubmit={handleSaveImap}
              method="POST"
              className="space-y-4"
            >
              <div className="flex items-center justify-between p-2.5 bg-lider-canvas border border-lider-border rounded-sm">
                <label htmlFor="imap-save-copy" className="text-xs font-medium text-lider-primary cursor-pointer flex-1">
                  Criar cópia na pasta Enviados da minha caixa de e-mail
                </label>
                <input
                  id="imap-save-copy"
                  name="save_copy_to_sent"
                  type="checkbox"
                  checked={saveCopyToSent}
                  onChange={(e) => setSaveCopyToSent(e.target.checked)}
                  className="accent-[#C49A45] w-4 h-4 cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="sm:col-span-2">
                  <label htmlFor="imap-host" className="block text-xs font-medium text-lider-secondary mb-1">
                    Servidor IMAP (opcional)
                  </label>
                  <input
                    id="imap-host"
                    name="imap_host"
                    type="text"
                    autoCorrect="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={imapHost}
                    onChange={(e) => setImapHost(e.target.value)}
                    placeholder={
                      statusData?.imap.resolved_imap_host
                        ? `Auto: ${statusData.imap.resolved_imap_host}`
                        : 'Ex: imap.claramail.com.br'
                    }
                    className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary"
                  />
                </div>

                <div>
                  <label htmlFor="imap-port" className="block text-xs font-medium text-lider-secondary mb-1">
                    Porta IMAP
                  </label>
                  <input
                    id="imap-port"
                    name="imap_port"
                    type="number"
                    min={1}
                    max={65535}
                    value={imapPort}
                    onChange={(e) => setImapPort(Number(e.target.value) || 993)}
                    className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary font-mono"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-end">
                <div className="sm:col-span-2">
                  <label htmlFor="imap-sent-folder" className="block text-xs font-medium text-lider-secondary mb-1">
                    Pasta Enviados (vazio = auto-detectar)
                  </label>
                  <input
                    id="imap-sent-folder"
                    name="imap_sent_folder"
                    type="text"
                    autoCorrect="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={imapSentFolder}
                    onChange={(e) => setImapSentFolder(e.target.value)}
                    placeholder="Auto-detectar (Sent / Enviados)"
                    className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary"
                  />
                </div>

                <label
                  htmlFor="imap-use-ssl"
                  className="flex items-center space-x-2 px-3 py-2 bg-lider-canvas border border-lider-border rounded-sm text-xs text-lider-primary cursor-pointer"
                >
                  <input
                    id="imap-use-ssl"
                    name="imap_use_ssl"
                    type="checkbox"
                    checked={imapUseSsl}
                    onChange={(e) => setImapUseSsl(e.target.checked)}
                    className="accent-[#C49A45] w-4 h-4 cursor-pointer"
                  />
                  <span>Usar SSL</span>
                </label>
              </div>

              {imapFeedback && (
                <div
                  role="status"
                  className={`p-2.5 rounded-sm text-xs border ${
                    imapFeedback.ok
                      ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                      : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                  }`}
                >
                  {imapFeedback.text}
                </div>
              )}

              {imapTestResult && (
                <div
                  role="status"
                  className={`p-2.5 rounded-sm text-xs border space-y-1.5 ${
                    imapTestResult.ok
                      ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                      : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                  }`}
                >
                  <div>{imapTestResult.message}</div>
                  {imapTestResult.ok && imapTestResult.available_folders.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      <span className="text-[10px] text-emerald-900 font-semibold mr-1">Pastas:</span>
                      {imapTestResult.available_folders.slice(0, 10).map((folder) => (
                        <button
                          key={folder}
                          type="button"
                          onClick={() => setImapSentFolder(folder)}
                          className="px-1.5 py-0.5 text-[10px] font-mono bg-white border border-emerald-300 rounded-xs hover:bg-emerald-100"
                          title="Clique para usar esta pasta"
                        >
                          {folder}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div className="pt-2 flex flex-wrap items-center justify-between gap-2 border-t border-lider-divider">
                <button
                  type="button"
                  onClick={handleTestImap}
                  disabled={testingImap}
                  className="inline-flex items-center space-x-1.5 px-3 py-1.5 text-xs font-medium border border-lider-border rounded-sm bg-lider-canvas hover:bg-lider-card text-lider-primary transition-colors disabled:opacity-50"
                >
                  <Mail className="w-3.5 h-3.5 text-lider-wood" />
                  <span>{testingImap ? 'Testando...' : 'Testar Pasta Enviados'}</span>
                </button>

                <button
                  type="submit"
                  disabled={savingImap}
                  className="inline-flex items-center space-x-1.5 px-4 py-1.5 bg-lider-primary text-white text-xs font-medium rounded-sm hover:bg-[#2A2A2A] transition-colors disabled:opacity-50"
                >
                  <span>{savingImap ? 'Salvando...' : 'Salvar Config. IMAP'}</span>
                </button>
              </div>
            </form>
          </div>
        </section>
      </div>

      {/* Bloco 3: Agendamentos Configurados */}
      <section className="bg-lider-card border border-lider-border rounded-md shadow-subtle overflow-hidden">
        <div className="px-6 py-4 border-b border-lider-divider flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-lider-primary">
              Agendamentos Configurados ({statusData?.jobs.length || 0})
            </h3>
            <p className="text-[11px] text-lider-tertiary mt-0.5">
              Cada agendamento executa a extração completa na intranet e envia os e-mails conforme os filtros abaixo.
            </p>
          </div>
          <button
            type="button"
            onClick={openCreateModal}
            className="inline-flex items-center space-x-1.5 px-3 py-1.5 text-xs font-medium border border-lider-border rounded-sm bg-lider-canvas hover:bg-lider-card text-lider-primary transition-colors"
          >
            <Plus className="w-3.5 h-3.5 text-lider-wood" />
            <span>Adicionar Horário</span>
          </button>
        </div>

        {!statusData || statusData.jobs.length === 0 ? (
          <div className="p-10 text-center space-y-3 text-xs text-lider-secondary">
            <Calendar className="w-9 h-9 text-lider-tertiary mx-auto" />
            <p className="font-semibold text-lider-primary">Nenhum agendamento cadastrado</p>
            <p className="text-lider-tertiary max-w-md mx-auto">
              Crie um horário programado para carregar os relatórios da intranet automaticamente e disparar os e-mails para os responsáveis.
            </p>
            <button
              type="button"
              onClick={openCreateModal}
              className="inline-flex items-center space-x-1.5 px-4 py-2 bg-lider-primary text-white text-xs font-medium rounded-sm hover:bg-[#2A2A2A]"
            >
              <Plus className="w-3.5 h-3.5 text-lider-wood" />
              <span>Criar Primeiro Agendamento</span>
            </button>
          </div>
        ) : (
          <div className="divide-y divide-lider-divider">
            {statusData.jobs.map((job) => {
              const recipientsLabel = job.send_all_contacts
                ? 'Todos os contatos cadastrados'
                : `${job.contact_ids.length} contato(s): ${job.contact_ids
                    .map((id) => contactsById[id]?.nome || id)
                    .slice(0, 3)
                    .join(', ')}${job.contact_ids.length > 3 ? '...' : ''}`;

              return (
                <div
                  key={job.id}
                  className="p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4 hover:bg-lider-canvas/40 transition-colors"
                >
                  <div className="flex items-start space-x-4">
                    <div className="px-3 py-2 bg-lider-canvas border border-lider-border rounded-sm text-center min-w-[76px]">
                      <div className="text-base font-mono font-bold text-lider-primary leading-none">
                        {job.horario}
                      </div>
                      <div className="text-[10px] text-lider-tertiary mt-1 uppercase">Horário</div>
                    </div>

                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <h4 className="text-sm font-semibold text-lider-primary">{job.nome}</h4>
                        <span
                          className={`px-2 py-0.5 rounded-xs text-[10px] font-semibold border ${
                            job.enabled && statusData.enabled
                              ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                              : 'bg-lider-canvas text-lider-tertiary border-lider-border'
                          }`}
                        >
                          {job.enabled ? (statusData.enabled ? 'Ativo' : 'Pausado (Global)') : 'Pausado'}
                        </span>
                        {job.last_run_status && (
                          <span
                            className={`px-2 py-0.5 rounded-xs text-[10px] font-medium border ${
                              job.last_run_status === 'SUCCESS'
                                ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                                : job.last_run_status === 'PARTIAL'
                                ? 'bg-amber-50 text-amber-800 border-amber-200'
                                : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                            }`}
                          >
                            Última: {job.last_run_status}
                          </span>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-lider-secondary">
                        <span>
                          <strong>Dias:</strong> {formatWeekdays(job.dias_semana)}
                          {job.pular_feriados ? ' (pula feriados)' : ''}
                        </span>
                        <span>
                          <strong>Janela:</strong> {job.dias_uteis} dias úteis
                        </span>
                        <span>
                          <strong>Filtro:</strong>{' '}
                          {job.tipo_filtro === 'TODOS'
                            ? 'Todos (P e C)'
                            : job.tipo_filtro === 'P'
                            ? 'Produzidos (P)'
                            : 'Comprados (C)'}
                        </span>
                        <span>
                          <strong>Destinatários:</strong> {recipientsLabel}
                          {job.only_with_errors ? ' (somente com erros)' : ''}
                        </span>
                      </div>

                      <div className="text-[11px] text-lider-tertiary font-mono">
                        Próxima execução: {job.next_run_at || 'Inativa / Aguardando ativação'}
                        {job.last_run_at ? ` | Última execução: ${job.last_run_at.replace('T', ' ').slice(0, 19)}` : ''}
                      </div>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => handleRunNow(job)}
                      disabled={!!statusData.active_run || !statusData.has_intranet_credentials}
                      title={
                        !statusData.has_intranet_credentials
                          ? 'Cadastre as credenciais da intranet primeiro'
                          : 'Executar extração e disparo agora'
                      }
                      className="inline-flex items-center space-x-1.5 px-3 py-1.5 bg-lider-primary text-white text-xs font-medium rounded-sm hover:bg-[#2A2A2A] transition-colors disabled:opacity-40"
                    >
                      <Play className="w-3 h-3 text-lider-wood" />
                      <span>Executar Agora</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleToggleJob(job)}
                      className="inline-flex items-center space-x-1 px-2.5 py-1.5 text-xs font-medium border border-lider-border rounded-sm bg-lider-canvas hover:bg-lider-card text-lider-primary transition-colors"
                    >
                      {job.enabled ? (
                        <>
                          <Pause className="w-3.5 h-3.5 text-amber-600" />
                          <span>Pausar</span>
                        </>
                      ) : (
                        <>
                          <Play className="w-3.5 h-3.5 text-emerald-600" />
                          <span>Ativar</span>
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      onClick={() => openEditModal(job)}
                      aria-label={`Editar ${job.nome}`}
                      className="p-1.5 text-lider-tertiary hover:text-lider-primary hover:bg-lider-canvas rounded-sm border border-lider-border transition-colors"
                    >
                      <Edit2 className="w-3.5 h-3.5" />
                    </button>

                    <button
                      type="button"
                      onClick={() => handleDeleteJob(job)}
                      aria-label={`Excluir ${job.nome}`}
                      className="p-1.5 text-lider-tertiary hover:text-lider-danger hover:bg-lider-dangerLight rounded-sm border border-lider-border transition-colors"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Bloco 4: Histórico de Execuções */}
      <section className="bg-lider-card border border-lider-border rounded-md shadow-subtle overflow-hidden">
        <div className="px-6 py-4 border-b border-lider-divider flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <History className="w-4 h-4 text-lider-wood" />
            <h3 className="text-sm font-semibold text-lider-primary">
              Histórico de Execuções do Agendador
            </h3>
          </div>
          <span className="text-[11px] text-lider-tertiary">{history.length} registro(s) recentes</span>
        </div>

        {history.length === 0 ? (
          <div className="p-8 text-center text-xs text-lider-tertiary">
            Nenhuma execução registrada pelo agendador até o momento.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-lider-canvas border-b border-lider-border text-[11px] font-semibold text-lider-tertiary uppercase tracking-wider">
                  <th className="p-3 w-8"></th>
                  <th className="p-3">Data / Hora</th>
                  <th className="p-3">Agendamento</th>
                  <th className="p-3 text-center">Origem</th>
                  <th className="p-3 text-center">Status</th>
                  <th className="p-3 text-center">Divergências</th>
                  <th className="p-3 text-center">E-mails</th>
                  <th className="p-3 text-center">Pasta Enviados</th>
                  <th className="p-3 text-right">Duração</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-lider-divider">
                {history.map((entry) => {
                  const isExpanded = expandedRunId === entry.run_id;
                  return (
                    <React.Fragment key={entry.run_id}>
                      <tr className="hover:bg-lider-canvas/40 transition-colors">
                        <td className="p-3 text-center">
                          <button
                            type="button"
                            onClick={() => setExpandedRunId(isExpanded ? null : entry.run_id)}
                            aria-label="Alternar detalhes da execução"
                            className="p-0.5 text-lider-tertiary hover:text-lider-primary"
                          >
                            {isExpanded ? (
                              <ChevronDown className="w-4 h-4" />
                            ) : (
                              <ChevronRight className="w-4 h-4" />
                            )}
                          </button>
                        </td>
                        <td className="p-3 font-mono text-[11px] text-lider-primary">
                          {entry.started_at.replace('T', ' ').slice(0, 19)}
                        </td>
                        <td className="p-3 font-medium text-lider-primary">{entry.job_name}</td>
                        <td className="p-3 text-center">
                          <span className="px-2 py-0.5 rounded-xs text-[10px] font-medium bg-lider-canvas border border-lider-border text-lider-secondary">
                            {entry.trigger === 'SCHEDULED' ? 'Agendado' : 'Manual'}
                          </span>
                        </td>
                        <td className="p-3 text-center">
                          <span
                            className={`px-2 py-0.5 rounded-xs text-[10px] font-semibold border ${
                              entry.status === 'SUCCESS'
                                ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                                : entry.status === 'PARTIAL'
                                ? 'bg-amber-50 text-amber-800 border-amber-200'
                                : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                            }`}
                            title={entry.error_message || ''}
                          >
                            {entry.status}
                          </span>
                        </td>
                        <td className="p-3 text-center font-mono">{entry.total_erros_encontrados}</td>
                        <td className="p-3 text-center font-mono">
                          {entry.total_emails_sent}/{entry.total_contacts_processed}
                        </td>
                        <td className="p-3 text-center font-mono">
                          {entry.total_saved_to_sent}/{entry.total_emails_sent}
                        </td>
                        <td className="p-3 text-right font-mono text-lider-secondary">
                          {entry.duration_seconds.toFixed(1)}s
                        </td>
                      </tr>

                      {isExpanded && (
                        <tr className="bg-lider-canvas/60">
                          <td colSpan={9} className="p-4 space-y-2">
                            {entry.error_message && (
                              <div className="p-2.5 bg-lider-dangerLight border border-lider-danger/20 text-lider-danger rounded-sm text-xs">
                                <strong>Erro:</strong> {entry.error_message}
                              </div>
                            )}
                            {entry.results && entry.results.length > 0 ? (
                              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                                {entry.results.map((r, idx) => (
                                  <div
                                    key={`${entry.run_id}-${r.contact_id}-${idx}`}
                                    className="p-2.5 bg-lider-card border border-lider-border rounded-sm flex items-center justify-between text-[11px]"
                                  >
                                    <div>
                                      <div className="font-semibold text-lider-primary">
                                        {r.contact_name}{' '}
                                        <span className="font-normal text-lider-tertiary">({r.email})</span>
                                      </div>
                                      <div className="text-lider-secondary mt-0.5">
                                        {r.total_erros} divergência(s) • {r.message}
                                      </div>
                                    </div>
                                    <span
                                      className={`px-1.5 py-0.5 rounded-xs font-mono text-[10px] border ${
                                        r.status === 'SENT'
                                          ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                                          : r.status === 'SIMULATED'
                                          ? 'bg-blue-50 text-blue-800 border-blue-200'
                                          : r.status === 'SKIPPED_NO_ERRORS'
                                          ? 'bg-lider-canvas text-lider-tertiary border-lider-border'
                                          : 'bg-lider-dangerLight text-lider-danger border-lider-danger/20'
                                      }`}
                                    >
                                      {r.status}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <div className="text-xs text-lider-tertiary">
                                Nenhum item de envio registrado nesta execução.
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Modal Criar / Editar Agendamento */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="bg-lider-card border border-lider-border rounded-md shadow-card w-full max-w-2xl max-h-[92vh] flex flex-col overflow-hidden animate-fadeIn">
            <div className="px-6 py-4 border-b border-lider-divider flex items-center justify-between bg-lider-card">
              <div>
                <span className="text-xs uppercase tracking-widest text-lider-wood font-medium">
                  {editingJob ? 'Editar Regra' : 'Novo Agendamento'}
                </span>
                <h3 id="job-modal-heading" className="text-lg font-semibold text-lider-primary">
                  {editingJob ? `Editar: ${editingJob.nome}` : 'Configurar Disparo Programado'}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setIsModalOpen(false)}
                aria-label="Fechar modal"
                className="text-lider-tertiary hover:text-lider-primary p-1 rounded-sm"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form
              aria-labelledby="job-modal-heading"
              onSubmit={handleSaveJob}
              method="POST"
              className="flex-1 overflow-y-auto p-6 space-y-5"
            >
              {jobFormError && (
                <div role="alert" className="p-3 bg-lider-dangerLight border border-lider-danger/20 text-lider-danger text-xs rounded-sm">
                  {jobFormError}
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="md:col-span-2">
                  <label htmlFor="job-nome" className="block text-xs font-medium text-lider-secondary mb-1">
                    Nome do Agendamento <span aria-hidden="true">*</span>
                  </label>
                  <input
                    id="job-nome"
                    name="nome"
                    type="text"
                    required
                    value={jobForm.nome}
                    onChange={(e) => setJobForm((prev) => ({ ...prev, nome: e.target.value }))}
                    placeholder="Ex: Envio Matinal Fábricas"
                    className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary"
                  />
                </div>

                <div>
                  <label htmlFor="job-horario" className="block text-xs font-medium text-lider-secondary mb-1">
                    Horário (HH:MM) <span aria-hidden="true">*</span>
                  </label>
                  <input
                    id="job-horario"
                    name="horario"
                    type="time"
                    required
                    value={jobForm.horario}
                    onChange={(e) => setJobForm((prev) => ({ ...prev, horario: e.target.value }))}
                    className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary font-mono"
                  />
                </div>
              </div>

              {/* Dias da Semana */}
              <fieldset className="border border-lider-border rounded-sm p-3 bg-lider-canvas/40">
                <legend className="text-xs font-medium text-lider-secondary px-1">
                  Dias da Semana ({jobForm.dias_semana.length} selecionado(s))
                </legend>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                  <div className="flex flex-wrap gap-2">
                    {WEEKDAYS.map((wd) => {
                      const checked = jobForm.dias_semana.includes(wd.value);
                      return (
                        <label
                          key={wd.value}
                          htmlFor={`wd-${wd.value}`}
                          className={`inline-flex items-center space-x-1.5 px-2.5 py-1.5 rounded-sm border text-xs cursor-pointer transition-colors ${
                            checked
                              ? 'bg-lider-card border-lider-wood text-lider-primary font-semibold'
                              : 'bg-lider-canvas border-lider-border text-lider-secondary'
                          }`}
                        >
                          <input
                            id={`wd-${wd.value}`}
                            name="dias_semana"
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleWeekday(wd.value)}
                            className="accent-[#C49A45] cursor-pointer"
                          />
                          <span>{wd.short}</span>
                        </label>
                      );
                    })}
                  </div>
                  <div className="flex items-center space-x-2 text-[11px]">
                    <button
                      type="button"
                      onClick={() => setJobForm((prev) => ({ ...prev, dias_semana: [0, 1, 2, 3, 4] }))}
                      className="text-lider-wood hover:underline font-medium"
                    >
                      Seg–Sex
                    </button>
                    <span className="text-lider-divider">|</span>
                    <button
                      type="button"
                      onClick={() => setJobForm((prev) => ({ ...prev, dias_semana: [0, 1, 2, 3, 4, 5, 6] }))}
                      className="text-lider-tertiary hover:underline"
                    >
                      Todos
                    </button>
                  </div>
                </div>

                <label htmlFor="job-pular-feriados" className="inline-flex items-center space-x-2 text-xs text-lider-primary cursor-pointer mt-1">
                  <input
                    id="job-pular-feriados"
                    name="pular_feriados"
                    type="checkbox"
                    checked={jobForm.pular_feriados}
                    onChange={(e) => setJobForm((prev) => ({ ...prev, pular_feriados: e.target.checked }))}
                    className="accent-[#C49A45] cursor-pointer"
                  />
                  <span>Pular feriados cadastrados (feriados.txt)</span>
                </label>
              </fieldset>

              {/* Janela e Tipo de Componente */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="job-dias-uteis" className="block text-xs font-medium text-lider-secondary mb-1">
                    Janela de Análise (Dias Úteis)
                  </label>
                  <input
                    id="job-dias-uteis"
                    name="dias_uteis"
                    type="number"
                    min={1}
                    max={60}
                    required
                    value={jobForm.dias_uteis}
                    onChange={(e) =>
                      setJobForm((prev) => ({
                        ...prev,
                        dias_uteis: Math.max(1, Math.min(60, parseInt(e.target.value, 10) || 3)),
                      }))
                    }
                    className="w-full px-3 py-2 text-xs bg-lider-canvas border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary font-mono"
                  />
                </div>

                <fieldset className="border border-lider-border rounded-sm p-2.5 bg-lider-canvas/40">
                  <legend className="text-xs font-medium text-lider-secondary px-1">
                    Tipo de Componente
                  </legend>
                  <div className="flex flex-wrap gap-3 text-xs">
                    {[
                      { value: 'TODOS', label: 'Todos (P e C)' },
                      { value: 'P', label: 'Produzidos (P)' },
                      { value: 'C', label: 'Comprados (C)' },
                    ].map((opt) => (
                      <label key={opt.value} className="inline-flex items-center space-x-1.5 cursor-pointer">
                        <input
                          type="radio"
                          name="tipo_filtro"
                          value={opt.value}
                          checked={jobForm.tipo_filtro === opt.value}
                          onChange={() =>
                            setJobForm((prev) => ({ ...prev, tipo_filtro: opt.value as 'TODOS' | 'P' | 'C' }))
                          }
                          className="accent-[#C49A45] cursor-pointer"
                        />
                        <span>{opt.label}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              </div>

              {/* Destinatários */}
              <fieldset className="border border-lider-border rounded-sm p-3 bg-lider-canvas/40 space-y-3">
                <legend className="text-xs font-medium text-lider-secondary px-1">
                  Destinatários Especificados
                </legend>

                <div className="flex flex-wrap gap-4 text-xs">
                  <label className="inline-flex items-center space-x-1.5 cursor-pointer">
                    <input
                      type="radio"
                      name="recipient_mode"
                      checked={jobForm.send_all_contacts}
                      onChange={() => setJobForm((prev) => ({ ...prev, send_all_contacts: true }))}
                      className="accent-[#C49A45] cursor-pointer"
                    />
                    <span>Todos os contatos cadastrados ({contacts.length})</span>
                  </label>

                  <label className="inline-flex items-center space-x-1.5 cursor-pointer">
                    <input
                      type="radio"
                      name="recipient_mode"
                      checked={!jobForm.send_all_contacts}
                      onChange={() => setJobForm((prev) => ({ ...prev, send_all_contacts: false }))}
                      className="accent-[#C49A45] cursor-pointer"
                    />
                    <span>Selecionar contatos específicos</span>
                  </label>
                </div>

                {!jobForm.send_all_contacts && (
                  <div className="space-y-2 pt-1">
                    <input
                      type="search"
                      value={contactSearch}
                      onChange={(e) => setContactSearch(e.target.value)}
                      placeholder="Filtrar contatos por nome, e-mail ou local..."
                      className="w-full px-3 py-1.5 text-xs bg-lider-card border border-lider-border rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-lider-wood text-lider-primary"
                    />
                    <div className="max-h-40 overflow-y-auto border border-lider-border rounded-sm bg-lider-card divide-y divide-lider-divider">
                      {filteredModalContacts.length === 0 ? (
                        <div className="p-3 text-xs text-lider-tertiary text-center">
                          Nenhum contato cadastrado encontrado.
                        </div>
                      ) : (
                        filteredModalContacts.map((c) => {
                          const checked = jobForm.contact_ids.includes(c.id);
                          return (
                            <label
                              key={c.id}
                              htmlFor={`job-ct-${c.id}`}
                              className="flex items-center justify-between px-3 py-2 text-xs hover:bg-lider-canvas/50 cursor-pointer"
                            >
                              <div className="flex items-center space-x-2.5">
                                <input
                                  id={`job-ct-${c.id}`}
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() => toggleJobContact(c.id)}
                                  className="accent-[#C49A45] cursor-pointer"
                                />
                                <div>
                                  <div className="font-medium text-lider-primary">{c.nome}</div>
                                  <div className="text-[10px] text-lider-tertiary font-mono">{c.email}</div>
                                </div>
                              </div>
                              <span className="text-[10px] text-lider-secondary font-mono">
                                {c.locais.length} local(is)
                              </span>
                            </label>
                          );
                        })
                      )}
                    </div>
                  </div>
                )}

                <label htmlFor="job-only-errors" className="inline-flex items-center space-x-2 text-xs text-lider-primary cursor-pointer pt-1">
                  <input
                    id="job-only-errors"
                    name="only_with_errors"
                    type="checkbox"
                    checked={jobForm.only_with_errors}
                    onChange={(e) => setJobForm((prev) => ({ ...prev, only_with_errors: e.target.checked }))}
                    className="accent-[#C49A45] cursor-pointer"
                  />
                  <span>Enviar apenas se o contato possuir erros de apontamento</span>
                </label>
              </fieldset>

              <div className="pt-3 border-t border-lider-divider flex items-center justify-end space-x-3">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  className="px-4 py-2 text-xs font-medium text-lider-secondary hover:bg-lider-canvas rounded-sm border border-lider-border transition-colors"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={savingJob}
                  className="px-5 py-2 bg-lider-primary text-white text-xs font-medium rounded-sm hover:bg-[#2A2A2A] transition-colors disabled:opacity-50"
                >
                  {savingJob ? 'Salvando...' : editingJob ? 'Salvar Alterações' : 'Criar Agendamento'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
