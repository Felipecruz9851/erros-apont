import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from backend.app.core.config import settings
from backend.app.engine.calculation import calculation_engine
from backend.app.engine.orchestrator import orchestrator
from backend.app.extraction.worker import ExtractionWorker
from backend.app.services.email_service import email_service

try:
    from Cryptodome.Cipher import AES as _AES
except ImportError:  # pragma: no cover - fallback caso pycryptodomex não esteja instalado
    _AES = None


class SchedulerService:
    """
    Gerencia o agendador automático de extração da intranet e disparo de e-mails
    enquanto o servidor FastAPI estiver online, incluindo persistência criptografada
    das credenciais da intranet e histórico das execuções.
    """

    MAX_HISTORY_ENTRIES = 100
    TICK_SECONDS = 15

    def __init__(
        self,
        config_file: Optional[str] = None,
        history_file: Optional[str] = None,
        key_file: Optional[str] = None,
    ):
        self.config_file = Path(config_file or settings.SCHEDULER_CONFIG_FILE)
        self.history_file = Path(history_file or settings.SCHEDULER_HISTORY_FILE)
        self.key_file = Path(key_file or settings.SCHEDULER_KEY_FILE)

        self._lock = threading.Lock()
        self._run_lock: Optional[asyncio.Lock] = None
        self._task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._running: bool = False
        self._active_run: Optional[Dict[str, Any]] = None

        self._ensure_storage()

    # ------------------------------------------------------------------
    # Persistência atômica e estrutura padrão
    # ------------------------------------------------------------------
    def _default_config(self) -> Dict[str, Any]:
        return {
            "enabled": True,
            "intranet_username": "",
            "intranet_password_enc": "",
            "imap": {
                "save_copy_to_sent": settings.IMAP_SAVE_SENT,
                "imap_host": settings.IMAP_HOST,
                "imap_port": settings.IMAP_PORT,
                "imap_use_ssl": settings.IMAP_USE_SSL,
                "imap_sent_folder": settings.IMAP_SENT_FOLDER,
            },
            "jobs": [],
            "updated_at": datetime.now().isoformat(),
        }

    def _ensure_storage(self) -> None:
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        self.key_file.parent.mkdir(parents=True, exist_ok=True)

        if not self.config_file.exists():
            self._write_json(self.config_file, self._default_config())
        if not self.history_file.exists():
            self._write_json(self.history_file, [])

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_file = path.with_suffix(".tmp")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        temp_file.replace(path)

    def _read_config(self) -> Dict[str, Any]:
        self._ensure_storage()
        default = self._default_config()
        try:
            with open(self.config_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if not isinstance(data, dict):
                    return default
        except (json.JSONDecodeError, OSError):
            return default

        # Garante chaves obrigatórias mesmo em arquivos migrados
        merged = {**default, **data}
        merged["imap"] = {**default["imap"], **(data.get("imap") or {})}
        if not isinstance(merged.get("jobs"), list):
            merged["jobs"] = []
        return merged

    def _read_history(self) -> List[Dict[str, Any]]:
        self._ensure_storage()
        try:
            with open(self.history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def _append_history(self, entry: Dict[str, Any]) -> None:
        with self._lock:
            history = self._read_history()
            history.append(entry)
            if len(history) > self.MAX_HISTORY_ENTRIES:
                history = history[-self.MAX_HISTORY_ENTRIES :]
            self._write_json(self.history_file, history)

    # ------------------------------------------------------------------
    # Criptografia das credenciais em repouso
    # ------------------------------------------------------------------
    def _get_or_create_key(self) -> bytes:
        self.key_file.parent.mkdir(parents=True, exist_ok=True)
        if self.key_file.exists():
            raw = self.key_file.read_bytes().strip()
            try:
                decoded = base64.urlsafe_b64decode(raw)
                if len(decoded) == 32:
                    return decoded
            except Exception:
                pass
            if len(raw) == 32:
                return raw

        key = secrets.token_bytes(32)
        temp_file = self.key_file.with_suffix(".tmp")
        temp_file.write_bytes(base64.urlsafe_b64encode(key))
        temp_file.replace(self.key_file)
        return key

    def _encrypt_secret(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        key = self._get_or_create_key()
        data = plaintext.encode("utf-8")

        if _AES is not None:
            nonce = secrets.token_bytes(12)
            cipher = _AES.new(key, _AES.MODE_GCM, nonce=nonce)
            ciphertext, tag = cipher.encrypt_and_digest(data)
            blob = base64.urlsafe_b64encode(nonce + tag + ciphertext).decode("ascii")
            return f"enc:v1:{blob}"

        # Fallback autenticado via HMAC-SHA256 + keystream SHA256-CTR
        nonce = secrets.token_bytes(16)
        stream = bytearray()
        counter = 0
        while len(stream) < len(data):
            block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
            stream.extend(block)
            counter += 1
        ciphertext = bytes(a ^ b for a, b in zip(data, stream[: len(data)]))
        mac = hmac.new(key, nonce + ciphertext, hashlib.sha256).digest()
        blob = base64.urlsafe_b64encode(nonce + mac + ciphertext).decode("ascii")
        return f"enc:hmac1:{blob}"

    def _decrypt_secret(self, token: str) -> str:
        if not token:
            return ""
        key = self._get_or_create_key()

        if token.startswith("enc:v1:") and _AES is not None:
            raw = base64.urlsafe_b64decode(token[len("enc:v1:") :].encode("ascii"))
            nonce, tag, ciphertext = raw[:12], raw[12:28], raw[28:]
            cipher = _AES.new(key, _AES.MODE_GCM, nonce=nonce)
            return cipher.decrypt_and_verify(ciphertext, tag).decode("utf-8")

        if token.startswith("enc:hmac1:"):
            raw = base64.urlsafe_b64decode(token[len("enc:hmac1:") :].encode("ascii"))
            nonce, mac, ciphertext = raw[:16], raw[16:48], raw[48:]
            expected = hmac.new(key, nonce + ciphertext, hashlib.sha256).digest()
            if not hmac.compare_digest(mac, expected):
                raise ValueError("Assinatura HMAC inválida ao descriptografar credencial.")
            stream = bytearray()
            counter = 0
            while len(stream) < len(ciphertext):
                block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
                stream.extend(block)
                counter += 1
            plain = bytes(a ^ b for a, b in zip(ciphertext, stream[: len(ciphertext)]))
            return plain.decode("utf-8")

        raise ValueError("Formato de credencial criptografada não suportado.")

    def get_decrypted_credentials(self) -> Dict[str, str]:
        with self._lock:
            cfg = self._read_config()
        username = str(cfg.get("intranet_username") or "").strip()
        enc_pass = str(cfg.get("intranet_password_enc") or "")
        password = ""
        if enc_pass:
            try:
                password = self._decrypt_secret(enc_pass)
            except Exception:
                password = ""
        return {"username": username, "password": password}

    def get_imap_config(self) -> Dict[str, Any]:
        with self._lock:
            cfg = self._read_config()
        return dict(cfg.get("imap") or {})

    # ------------------------------------------------------------------
    # Cálculo de próxima execução
    # ------------------------------------------------------------------
    @staticmethod
    def compute_next_run(
        job: Dict[str, Any],
        now: Optional[datetime] = None,
        holidays: Optional[Set[str]] = None,
        master_enabled: bool = True,
    ) -> Optional[str]:
        if not master_enabled or not job.get("enabled"):
            return None
        dias = {int(d) for d in (job.get("dias_semana") or []) if 0 <= int(d) <= 6}
        if not dias:
            return None

        horario = str(job.get("horario") or "")
        try:
            hh_str, mm_str = horario.split(":", 1)
            hh, mm = int(hh_str), int(mm_str)
        except Exception:
            return None

        ref = now or datetime.now()
        pular_feriados = bool(job.get("pular_feriados", True))
        holidays_set = holidays if holidays is not None else (
            calculation_engine.load_feriados() if pular_feriados else set()
        )
        last_slot = job.get("last_triggered_slot")

        for offset in range(0, 32):
            day_dt = (ref + timedelta(days=offset)).replace(
                hour=hh, minute=mm, second=0, microsecond=0
            )
            if day_dt.weekday() not in dias:
                continue
            date_str = day_dt.strftime("%Y-%m-%d")
            if pular_feriados and date_str in holidays_set:
                continue

            slot = f"{date_str} {hh:02d}:{mm:02d}"
            # Se é hoje e já passou ou já disparou neste minuto, avança
            if offset == 0:
                if day_dt < ref.replace(second=0, microsecond=0):
                    continue
                if day_dt == ref.replace(second=0, microsecond=0) and last_slot == slot:
                    continue
            return slot

        return None

    # ------------------------------------------------------------------
    # Leitura e atualização de configuração / status
    # ------------------------------------------------------------------
    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            cfg = self._read_config()

        now = datetime.now()
        holidays = calculation_engine.load_feriados()
        master_enabled = bool(cfg.get("enabled", True))
        intranet_user = str(cfg.get("intranet_username") or "").strip()
        has_password = bool(cfg.get("intranet_password_enc"))

        jobs_out: List[Dict[str, Any]] = []
        for j in cfg.get("jobs", []):
            item = dict(j)
            item["next_run_at"] = self.compute_next_run(
                item, now=now, holidays=holidays, master_enabled=master_enabled
            )
            jobs_out.append(item)

        resolved_imap = email_service.resolve_imap_settings(cfg.get("imap"))

        return {
            "scheduler_running": self._running,
            "enabled": master_enabled,
            "server_time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "has_intranet_credentials": bool(intranet_user and has_password),
            "intranet_username": intranet_user,
            "smtp_configured": bool(settings.SMTP_HOST and not settings.SMTP_SIMULATION_MODE),
            "smtp_host": settings.SMTP_HOST,
            "smtp_from": settings.SMTP_FROM,
            "smtp_user": settings.SMTP_USER,
            "imap": {
                "save_copy_to_sent": bool(cfg["imap"].get("save_copy_to_sent", True)),
                "imap_host": str(cfg["imap"].get("imap_host") or ""),
                "resolved_imap_host": resolved_imap.get("imap_host", ""),
                "imap_port": int(cfg["imap"].get("imap_port") or 993),
                "imap_use_ssl": bool(cfg["imap"].get("imap_use_ssl", True)),
                "imap_sent_folder": str(cfg["imap"].get("imap_sent_folder") or ""),
            },
            "active_run": dict(self._active_run) if self._active_run else None,
            "jobs": jobs_out,
        }

    def update_config(
        self,
        enabled: Optional[bool] = None,
        intranet_username: Optional[str] = None,
        intranet_password: Optional[str] = None,
        clear_credentials: bool = False,
        imap: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            cfg = self._read_config()

            if enabled is not None:
                cfg["enabled"] = bool(enabled)

            if clear_credentials:
                cfg["intranet_username"] = ""
                cfg["intranet_password_enc"] = ""
            else:
                if intranet_username is not None:
                    cfg["intranet_username"] = intranet_username.strip()
                if intranet_password is not None and intranet_password != "":
                    cfg["intranet_password_enc"] = self._encrypt_secret(intranet_password)

            if imap is not None:
                cur_imap = dict(cfg.get("imap") or {})
                if "save_copy_to_sent" in imap and imap["save_copy_to_sent"] is not None:
                    cur_imap["save_copy_to_sent"] = bool(imap["save_copy_to_sent"])
                if "imap_host" in imap and imap["imap_host"] is not None:
                    cur_imap["imap_host"] = str(imap["imap_host"]).strip()
                if "imap_port" in imap and imap["imap_port"] is not None:
                    cur_imap["imap_port"] = int(imap["imap_port"])
                if "imap_use_ssl" in imap and imap["imap_use_ssl"] is not None:
                    cur_imap["imap_use_ssl"] = bool(imap["imap_use_ssl"])
                if "imap_sent_folder" in imap and imap["imap_sent_folder"] is not None:
                    cur_imap["imap_sent_folder"] = str(imap["imap_sent_folder"]).strip()
                cfg["imap"] = cur_imap

            cfg["updated_at"] = datetime.now().isoformat()
            self._write_json(self.config_file, cfg)

        return self.get_status()

    # ------------------------------------------------------------------
    # CRUD de Agendamentos (Jobs)
    # ------------------------------------------------------------------
    def _normalize_job_fields(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        dias = sorted(list({int(d) for d in payload.get("dias_semana", [0, 1, 2, 3, 4]) if 0 <= int(d) <= 6}))
        tipo = str(payload.get("tipo_filtro") or "TODOS").strip().upper()
        if tipo not in {"TODOS", "P", "C"}:
            tipo = "TODOS"
        send_all = bool(payload.get("send_all_contacts", True))
        contact_ids = [] if send_all else [str(cid).strip() for cid in (payload.get("contact_ids") or []) if str(cid).strip()]
        fabricas = [str(f).strip().upper() for f in (payload.get("fabricas") or []) if str(f).strip()] or None

        return {
            "nome": str(payload.get("nome") or "Envio Automático").strip(),
            "enabled": bool(payload.get("enabled", True)),
            "horario": str(payload.get("horario")).strip(),
            "dias_semana": dias,
            "pular_feriados": bool(payload.get("pular_feriados", True)),
            "dias_uteis": max(1, min(60, int(payload.get("dias_uteis", 3)))),
            "tipo_filtro": tipo,
            "send_all_contacts": send_all,
            "contact_ids": contact_ids,
            "only_with_errors": bool(payload.get("only_with_errors", True)),
            "fabricas": fabricas,
        }

    def create_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now_iso = datetime.now().isoformat()
        normalized = self._normalize_job_fields(payload)
        job = {
            "id": f"job_{uuid.uuid4().hex[:8]}",
            **normalized,
            "last_triggered_slot": None,
            "last_run_at": None,
            "last_run_status": None,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        with self._lock:
            cfg = self._read_config()
            cfg["jobs"].append(job)
            cfg["updated_at"] = now_iso
            self._write_json(self.config_file, cfg)

        master_enabled = bool(cfg.get("enabled", True))
        job["next_run_at"] = self.compute_next_run(job, master_enabled=master_enabled)
        return job

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cfg = self._read_config()
        for j in cfg.get("jobs", []):
            if j.get("id") == job_id:
                return dict(j)
        return None

    def update_job(self, job_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        now_iso = datetime.now().isoformat()
        with self._lock:
            cfg = self._read_config()
            updated_job = None
            for idx, existing in enumerate(cfg.get("jobs", [])):
                if existing.get("id") == job_id:
                    merged_in = {**existing, **payload}
                    normalized = self._normalize_job_fields(merged_in)
                    updated_job = {
                        **existing,
                        **normalized,
                        "updated_at": now_iso,
                    }
                    # Se mudou o horário, limpa last_triggered_slot para permitir novo horário hoje
                    if existing.get("horario") != updated_job.get("horario"):
                        updated_job["last_triggered_slot"] = None
                    cfg["jobs"][idx] = updated_job
                    cfg["updated_at"] = now_iso
                    self._write_json(self.config_file, cfg)
                    break

        if not updated_job:
            return None
        updated_job["next_run_at"] = self.compute_next_run(
            updated_job, master_enabled=bool(cfg.get("enabled", True))
        )
        return updated_job

    def toggle_job(self, job_id: str, enabled: Optional[bool] = None) -> Optional[Dict[str, Any]]:
        now_iso = datetime.now().isoformat()
        with self._lock:
            cfg = self._read_config()
            toggled = None
            for idx, existing in enumerate(cfg.get("jobs", [])):
                if existing.get("id") == job_id:
                    new_state = (not bool(existing.get("enabled"))) if enabled is None else bool(enabled)
                    existing["enabled"] = new_state
                    existing["updated_at"] = now_iso
                    cfg["jobs"][idx] = existing
                    cfg["updated_at"] = now_iso
                    self._write_json(self.config_file, cfg)
                    toggled = dict(existing)
                    break

        if not toggled:
            return None
        toggled["next_run_at"] = self.compute_next_run(
            toggled, master_enabled=bool(cfg.get("enabled", True))
        )
        return toggled

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            cfg = self._read_config()
            orig_len = len(cfg.get("jobs", []))
            cfg["jobs"] = [j for j in cfg.get("jobs", []) if j.get("id") != job_id]
            if len(cfg["jobs"]) < orig_len:
                cfg["updated_at"] = datetime.now().isoformat()
                self._write_json(self.config_file, cfg)
                return True
            return False

    def get_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            history = self._read_history()
        return list(reversed(history[-max(1, min(100, limit)) :]))

    # ------------------------------------------------------------------
    # Testes de Conectividade (Intranet & IMAP)
    # ------------------------------------------------------------------
    async def test_intranet_credentials(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ) -> Dict[str, Any]:
        saved = self.get_decrypted_credentials()
        user = (username or "").strip() or saved["username"]
        pwd = password if (password is not None and password != "") else saved["password"]

        if not user or not pwd:
            return {
                "ok": False,
                "username": user,
                "message": "Informe usuário e senha da intranet (ou salve-os antes de testar).",
            }

        try:
            async with ExtractionWorker(username=user, password=pwd, timeout=30.0) as worker:
                await worker.login()
            return {
                "ok": True,
                "username": user,
                "message": f"Login na intranet validado com sucesso para '{user}'.",
            }
        except Exception as e:
            return {
                "ok": False,
                "username": user,
                "message": f"Falha ao autenticar na intranet: {str(e)}",
            }

    async def test_imap_connection(self, imap_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await asyncio.to_thread(email_service.test_imap_connection, imap_override)

    # ------------------------------------------------------------------
    # Ciclo de Vida em Background & Disparo no Horário
    # ------------------------------------------------------------------
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._run_lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="scheduler-background-loop")

    async def stop(self) -> None:
        self._running = False
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while self._running:
            try:
                await self.check_and_trigger_due_jobs()
            except Exception:
                pass

            if self._stop_event is None:
                await asyncio.sleep(self.TICK_SECONDS)
            else:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self.TICK_SECONDS)
                    break
                except asyncio.TimeoutError:
                    continue

    async def check_and_trigger_due_jobs(
        self,
        now: Optional[datetime] = None,
        run_inline: bool = False,
    ) -> List[str]:
        """
        Verifica agendamentos devidos no minuto atual e os dispara com deduplicação por slot.
        """
        current = now or datetime.now()
        date_str = current.strftime("%Y-%m-%d")
        time_str = current.strftime("%H:%M")
        slot = f"{date_str} {time_str}"
        weekday = current.weekday()
        holidays = calculation_engine.load_feriados()

        due_job_ids: List[str] = []
        with self._lock:
            cfg = self._read_config()
            if not cfg.get("enabled", True):
                return []

            modified = False
            for idx, job in enumerate(cfg.get("jobs", [])):
                if not job.get("enabled"):
                    continue
                if str(job.get("horario")) != time_str:
                    continue
                dias = {int(d) for d in (job.get("dias_semana") or [])}
                if weekday not in dias:
                    continue
                if job.get("pular_feriados", True) and date_str in holidays:
                    continue
                if job.get("last_triggered_slot") == slot:
                    continue

                # Marca o slot antes de disparar para evitar duplicação
                cfg["jobs"][idx]["last_triggered_slot"] = slot
                cfg["jobs"][idx]["updated_at"] = datetime.now().isoformat()
                modified = True
                due_job_ids.append(job["id"])

            if modified:
                cfg["updated_at"] = datetime.now().isoformat()
                self._write_json(self.config_file, cfg)

        for jid in due_job_ids:
            if run_inline:
                await self.run_job(jid, trigger="SCHEDULED", data_ref_override=date_str)
            else:
                asyncio.create_task(
                    self.run_job(jid, trigger="SCHEDULED", data_ref_override=date_str)
                )

        return due_job_ids

    def _update_job_last_run(self, job_id: str, status: str) -> None:
        now_iso = datetime.now().isoformat()
        with self._lock:
            cfg = self._read_config()
            for idx, j in enumerate(cfg.get("jobs", [])):
                if j.get("id") == job_id:
                    cfg["jobs"][idx]["last_run_at"] = now_iso
                    cfg["jobs"][idx]["last_run_status"] = status
                    cfg["jobs"][idx]["updated_at"] = now_iso
                    self._write_json(self.config_file, cfg)
                    break

    async def run_job(
        self,
        job_id: str,
        trigger: str = "SCHEDULED",
        data_ref_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Executa extração completa na intranet + cálculo de divergências + envio de e-mails
        com cópia automática para pasta Enviados.
        """
        if self._run_lock is None:
            self._run_lock = asyncio.Lock()

        async with self._run_lock:
            job = self.get_job(job_id)
            if not job:
                raise ValueError(f"Agendamento '{job_id}' não encontrado.")

            run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
            started_dt = datetime.now()
            started_iso = started_dt.isoformat()
            data_ref = data_ref_override or started_dt.strftime("%Y-%m-%d")

            self._active_run = {
                "run_id": run_id,
                "job_id": job_id,
                "job_name": job.get("nome", ""),
                "trigger": trigger,
                "stage": "STARTING",
                "execution_id": None,
                "started_at": started_iso,
            }

            try:
                creds = self.get_decrypted_credentials()
                username = creds["username"]
                password = creds["password"]

                if not username or not password:
                    err_msg = "Credenciais da intranet não cadastradas no agendador."
                    entry = {
                        "run_id": run_id,
                        "job_id": job_id,
                        "job_name": job.get("nome", ""),
                        "trigger": trigger,
                        "started_at": started_iso,
                        "finished_at": datetime.now().isoformat(),
                        "duration_seconds": round((datetime.now() - started_dt).total_seconds(), 2),
                        "status": "FAILED",
                        "execution_id": None,
                        "data_ref": data_ref,
                        "dias_uteis": job.get("dias_uteis", 3),
                        "total_erros_encontrados": 0,
                        "total_contacts_processed": 0,
                        "total_emails_sent": 0,
                        "total_saved_to_sent": 0,
                        "error_message": err_msg,
                        "results": [],
                    }
                    self._update_job_last_run(job_id, "FAILED")
                    self._append_history(entry)
                    return entry

                # 1. Cria contexto e executa pipeline completo com credenciais da intranet
                ctx = orchestrator.create_execution()
                ctx.dias_uteis = int(job.get("dias_uteis", 3))
                ctx.data_ref = data_ref

                self._active_run["execution_id"] = ctx.execution_id
                self._active_run["stage"] = "PIPELINE_RUNNING"

                await orchestrator._run_stages(
                    ctx=ctx,
                    username=username,
                    password=password,
                    data_inicio="2000-01-01",
                    data_fim=data_ref,
                    dias_uteis=int(job.get("dias_uteis", 3)),
                    fabricas=job.get("fabricas") or None,
                    debug=False,
                )

                if ctx.state != "COMPLETED":
                    err_msg = ctx.error_message or f"Pipeline encerrou com estado {ctx.state}."
                    entry = {
                        "run_id": run_id,
                        "job_id": job_id,
                        "job_name": job.get("nome", ""),
                        "trigger": trigger,
                        "started_at": started_iso,
                        "finished_at": datetime.now().isoformat(),
                        "duration_seconds": round((datetime.now() - started_dt).total_seconds(), 2),
                        "status": "FAILED",
                        "execution_id": ctx.execution_id,
                        "data_ref": data_ref,
                        "dias_uteis": int(job.get("dias_uteis", 3)),
                        "total_erros_encontrados": 0,
                        "total_contacts_processed": 0,
                        "total_emails_sent": 0,
                        "total_saved_to_sent": 0,
                        "error_message": err_msg,
                        "results": [],
                    }
                    self._update_job_last_run(job_id, "FAILED")
                    self._append_history(entry)
                    return entry

                # 2. Dispara e-mails para os contatos configurados
                self._active_run["stage"] = "SENDING_EMAILS"
                imap_cfg = self.get_imap_config()
                send_all = bool(job.get("send_all_contacts", True))
                only_with_errors = bool(job.get("only_with_errors", True))
                contact_ids = None if send_all else (job.get("contact_ids") or [])

                dispatch_res = await asyncio.to_thread(
                    email_service.dispatch_for_contacts,
                    execution_id=ctx.execution_id,
                    contact_ids=contact_ids,
                    send_all_with_errors=only_with_errors if send_all else False,
                    only_with_errors=only_with_errors,
                    tipo_filtro=job.get("tipo_filtro", "TODOS"),
                    save_to_sent=bool(imap_cfg.get("save_copy_to_sent", True)),
                    imap_override=imap_cfg,
                )

                results_list = dispatch_res.get("results", [])
                total_processed = int(dispatch_res.get("total_processed", len(results_list)))
                total_sent = int(dispatch_res.get("total_sent", 0))
                total_saved = sum(1 for r in results_list if r.get("saved_to_sent"))
                failed_items = [r for r in results_list if r.get("status") == "FAILED"]

                summary = (ctx.final_response or {}).get("summary") or {}
                total_erros = int(summary.get("total_erros_apontamento", 0))

                if failed_items and total_sent == 0:
                    final_status = "FAILED"
                elif failed_items:
                    final_status = "PARTIAL"
                else:
                    final_status = "SUCCESS"

                entry = {
                    "run_id": run_id,
                    "job_id": job_id,
                    "job_name": job.get("nome", ""),
                    "trigger": trigger,
                    "started_at": started_iso,
                    "finished_at": datetime.now().isoformat(),
                    "duration_seconds": round((datetime.now() - started_dt).total_seconds(), 2),
                    "status": final_status,
                    "execution_id": ctx.execution_id,
                    "data_ref": data_ref,
                    "dias_uteis": int(job.get("dias_uteis", 3)),
                    "total_erros_encontrados": total_erros,
                    "total_contacts_processed": total_processed,
                    "total_emails_sent": total_sent,
                    "total_saved_to_sent": total_saved,
                    "error_message": None if final_status == "SUCCESS" else f"{len(failed_items)} falha(s) no envio de e-mail.",
                    "results": results_list,
                }
                self._update_job_last_run(job_id, final_status)
                self._append_history(entry)
                return entry
            except Exception as e:
                entry = {
                    "run_id": run_id,
                    "job_id": job_id,
                    "job_name": job.get("nome", ""),
                    "trigger": trigger,
                    "started_at": started_iso,
                    "finished_at": datetime.now().isoformat(),
                    "duration_seconds": round((datetime.now() - started_dt).total_seconds(), 2),
                    "status": "FAILED",
                    "execution_id": self._active_run.get("execution_id") if self._active_run else None,
                    "data_ref": data_ref,
                    "dias_uteis": int(job.get("dias_uteis", 3)),
                    "total_erros_encontrados": 0,
                    "total_contacts_processed": 0,
                    "total_emails_sent": 0,
                    "total_saved_to_sent": 0,
                    "error_message": str(e),
                    "results": [],
                }
                self._update_job_last_run(job_id, "FAILED")
                self._append_history(entry)
                return entry
            finally:
                self._active_run = None


scheduler_service = SchedulerService()
email_service.set_imap_config_provider(scheduler_service.get_imap_config)
