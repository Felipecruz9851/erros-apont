import asyncio
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator

from backend.app.services.scheduler_service import scheduler_service

router = APIRouter()


class ImapConfigPayload(BaseModel):
    save_copy_to_sent: Optional[bool] = Field(default=None, description="Salvar cópia dos e-mails na pasta Enviados")
    imap_host: Optional[str] = Field(default=None, description="Servidor IMAP (vazio = auto-deriva de SMTP_HOST)")
    imap_port: Optional[int] = Field(default=None, ge=1, le=65535, description="Porta IMAP (993 para SSL)")
    imap_use_ssl: Optional[bool] = Field(default=None, description="Usar SSL/TLS na conexão IMAP")
    imap_sent_folder: Optional[str] = Field(default=None, description="Pasta Enviados (vazio = auto-detectar)")


class SchedulerConfigUpdateRequest(BaseModel):
    enabled: Optional[bool] = Field(default=None, description="Ativa ou pausa o agendador globalmente")
    intranet_username: Optional[str] = Field(default=None, description="Usuário de acesso à intranet")
    intranet_password: Optional[str] = Field(default=None, description="Senha da intranet (em branco preserva a salva)")
    clear_credentials: bool = Field(default=False, description="Se true, remove as credenciais salvas")
    imap: Optional[ImapConfigPayload] = Field(default=None, description="Configurações de cópia IMAP na pasta Enviados")


class TestIntranetRequest(BaseModel):
    username: Optional[str] = Field(default=None, description="Usuário opcional para testar antes de salvar")
    password: Optional[str] = Field(default=None, description="Senha opcional para testar antes de salvar")


class TestImapRequest(BaseModel):
    save_copy_to_sent: Optional[bool] = Field(default=True)
    imap_host: Optional[str] = Field(default=None)
    imap_port: Optional[int] = Field(default=None, ge=1, le=65535)
    imap_use_ssl: Optional[bool] = Field(default=None)
    imap_sent_folder: Optional[str] = Field(default=None)


class SchedulerJobRequest(BaseModel):
    nome: str = Field(..., min_length=1, max_length=100, description="Nome identificador do agendamento")
    enabled: bool = Field(default=True, description="Se o agendamento está ativo")
    horario: str = Field(..., pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="Horário no formato HH:MM")
    dias_semana: List[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4], description="Dias da semana (0=Seg .. 6=Dom)")
    pular_feriados: bool = Field(default=True, description="Não executar em feriados cadastrados")
    dias_uteis: int = Field(default=3, ge=1, le=60, description="Janela de dias úteis da auditoria")
    tipo_filtro: Literal["TODOS", "P", "C"] = Field(default="TODOS", description="Filtro de tipo de componente")
    send_all_contacts: bool = Field(default=True, description="Enviar para todos os contatos cadastrados")
    contact_ids: List[str] = Field(default_factory=list, description="Lista de IDs de contatos específicos")
    only_with_errors: bool = Field(default=True, description="Enviar apenas para contatos que possuam divergências")
    fabricas: Optional[List[str]] = Field(default=None, description="Filtro opcional de fábricas")

    @field_validator("nome")
    @classmethod
    def validate_nome(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Informe um nome válido para o agendamento.")
        return clean

    @field_validator("dias_semana")
    @classmethod
    def validate_dias_semana(cls, v: List[int]) -> List[int]:
        if not v:
            raise ValueError("Selecione ao menos um dia da semana.")
        invalid = [d for d in v if d < 0 or d > 6]
        if invalid:
            raise ValueError("Dias da semana devem estar entre 0 (Segunda) e 6 (Domingo).")
        return sorted(list(set(v)))

    @model_validator(mode="after")
    def validate_recipients(self) -> "SchedulerJobRequest":
        if not self.send_all_contacts and not [c for c in self.contact_ids if str(c).strip()]:
            raise ValueError("Selecione ao menos um contato ou habilite o envio para todos os contatos.")
        return self


class ToggleJobRequest(BaseModel):
    enabled: Optional[bool] = Field(default=None, description="Novo estado opcional; omitido alterna o atual")


@router.get("/status", summary="Estado atual do agendador, credenciais (mascaradas), IMAP e agendamentos")
def get_scheduler_status():
    return scheduler_service.get_status()


@router.put("/config", summary="Atualiza chave mestre, credenciais da intranet e configuração IMAP")
def update_scheduler_config(payload: SchedulerConfigUpdateRequest):
    imap_dict = payload.imap.model_dump(exclude_none=True) if payload.imap is not None else None
    return scheduler_service.update_config(
        enabled=payload.enabled,
        intranet_username=payload.intranet_username,
        intranet_password=payload.intranet_password,
        clear_credentials=payload.clear_credentials,
        imap=imap_dict,
    )


@router.post("/test-intranet", summary="Testa login na intranet com as credenciais informadas ou salvas")
async def test_intranet_login(payload: Optional[TestIntranetRequest] = None):
    u = payload.username if payload else None
    p = payload.password if payload else None
    return await scheduler_service.test_intranet_credentials(username=u, password=p)


@router.post("/test-imap", summary="Testa autenticação IMAP e detecta a pasta Enviados")
async def test_imap_sent_folder(payload: Optional[TestImapRequest] = None):
    override = payload.model_dump(exclude_none=True) if payload is not None else None
    return await scheduler_service.test_imap_connection(imap_override=override)


@router.post("/jobs", status_code=status.HTTP_201_CREATED, summary="Cria um novo agendamento de e-mails")
def create_scheduler_job(payload: SchedulerJobRequest):
    return scheduler_service.create_job(payload.model_dump())


@router.put("/jobs/{job_id}", summary="Atualiza um agendamento existente")
def update_scheduler_job(job_id: str, payload: SchedulerJobRequest):
    updated = scheduler_service.update_job(job_id, payload.model_dump())
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agendamento não encontrado")
    return updated


@router.patch("/jobs/{job_id}/toggle", summary="Ativa ou pausa um agendamento específico")
def toggle_scheduler_job(job_id: str, payload: Optional[ToggleJobRequest] = None):
    enabled = payload.enabled if payload is not None else None
    toggled = scheduler_service.toggle_job(job_id, enabled=enabled)
    if not toggled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agendamento não encontrado")
    return toggled


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Exclui um agendamento")
def delete_scheduler_job(job_id: str):
    deleted = scheduler_service.delete_job(job_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agendamento não encontrado")
    return None


@router.post("/jobs/{job_id}/run-now", status_code=status.HTTP_202_ACCEPTED, summary="Dispara manualmente um agendamento agora")
async def run_scheduler_job_now(job_id: str):
    job = scheduler_service.get_job(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agendamento não encontrado")

    if scheduler_service._active_run is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma execução agendada em andamento. Aguarde a conclusão.",
        )

    creds = scheduler_service.get_decrypted_credentials()
    if not creds["username"] or not creds["password"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cadastre usuário e senha da intranet no agendador antes de executar.",
        )

    asyncio.create_task(scheduler_service.run_job(job_id, trigger="MANUAL"))
    return {
        "status": "STARTED",
        "job_id": job_id,
        "message": f"Execução do agendamento '{job.get('nome')}' iniciada em background.",
    }


@router.get("/history", summary="Lista o histórico das execuções do agendador")
def get_scheduler_history(limit: int = Query(default=30, ge=1, le=100)):
    return {"items": scheduler_service.get_history(limit=limit)}
