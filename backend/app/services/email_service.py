import html
import imaplib
import json
import re
import smtplib
import threading
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.app.core.config import settings
from backend.app.engine.orchestrator import orchestrator
from backend.app.services.contacts_service import contacts_service


class EmailService:
    """
    Serviço de compilação de ordens passíveis de erro e disparo de e-mails para contatos industriais.
    """

    _SENT_FOLDER_CANDIDATES = [
        "enviados",
        "sent",
        "sent items",
        "itens enviados",
        "sent messages",
        "sent mail",
        "inbox.enviados",
        "inbox.sent",
        "[gmail]/e-mails enviados",
        "[gmail]/sent mail",
    ]

    def __init__(self):
        self.sent_file = Path(settings.SENT_EMAILS_FILE)
        self._lock = threading.Lock()
        self._imap_config_provider: Optional[Callable[[], Dict[str, Any]]] = None
        self._ensure_storage()

    def set_imap_config_provider(self, provider: Optional[Callable[[], Dict[str, Any]]]) -> None:
        """Registra um provedor dinâmico de configurações IMAP (ex.: scheduler_service)."""
        self._imap_config_provider = provider

    def _ensure_storage(self) -> None:
        self.sent_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.sent_file.exists():
            with open(self.sent_file, "w", encoding="utf-8") as f:
                json.dump([], f, ensure_ascii=False, indent=2)

    def _log_sent_email(self, record: Dict[str, Any]) -> None:
        with self._lock:
            try:
                self._ensure_storage()
                data = []
                if self.sent_file.exists():
                    try:
                        with open(self.sent_file, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            if not isinstance(data, list):
                                data = []
                    except Exception:
                        data = []
                data.append(record)
                temp = self.sent_file.with_suffix(".tmp")
                with open(temp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                temp.replace(self.sent_file)
            except Exception:
                pass

    def get_greeting(self) -> str:
        """
        Retorna 'Bom dia' ou 'Boa tarde' a depender do horário local.
        """
        current_hour = datetime.now().hour
        return "Bom dia" if current_hour < 12 else "Boa tarde"

    def get_execution_data(
        self, execution_id: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], int, str]:
        """
        Recupera os registros de resultado, dias_uteis e data_ref da execução indicada ou da mais recente.
        """
        ctx = None
        if execution_id and execution_id != "latest":
            ctx = orchestrator.get_context(execution_id)
        else:
            # Pega o contexto mais recente
            contexts = list(orchestrator._contexts.values())
            if contexts:
                ctx = contexts[-1]

        if not ctx:
            return [], 3, ""

        dias_uteis = getattr(ctx, "dias_uteis", 3)
        data_ref = getattr(ctx, "data_ref", "")

        records: List[Dict[str, Any]] = []
        if ctx.final_response and "records" in ctx.final_response:
            records = ctx.final_response["records"]
        elif hasattr(ctx, "divergences_df") and not ctx.divergences_df.empty:
            records = ctx.divergences_df.to_dict(orient="records")

        return records, dias_uteis, data_ref

    def filter_errors_for_contact(
        self,
        records: List[Dict[str, Any]],
        locais: List[str],
        tipo_filtro: Optional[str] = "TODOS",
    ) -> List[Dict[str, Any]]:
        """
        Filtra ordens passíveis de erro pertencentes aos locais de produção do contato,
        com suporte opcional a filtro de tipo ('TODOS', 'C', 'P').
        """
        if not records or not locais:
            return []

        target_locais = {str(l).strip().upper() for l in locais if str(l).strip()}
        tipo_norm = str(tipo_filtro or "TODOS").strip().upper()
        filtered: List[Dict[str, Any]] = []

        for r in records:
            # Considera apenas divergências/erros reais (ignora status OK)
            status = str(r.get("status_divergencia", "")).upper()
            sev = str(r.get("severidade", "")).upper()
            deficit = float(r.get("deficit_saldo", 0.0) or 0.0)

            is_error = (status != "OK") and (sev != "OK" or deficit > 0)
            if not is_error:
                continue

            r_local = str(r.get("local_producao", "")).strip().upper()
            r_fab = str(r.get("fabrica", "")).strip().upper()
            # Prioriza estritamente o local de produção do componente; se ausente, usa a fábrica
            comp_local = r_local if r_local else r_fab

            if comp_local not in target_locais:
                continue

            # Filtro por tipo de componente
            if tipo_norm in ["C", "P"]:
                tipo_comp = str(r.get("tipo_componente", "C")).strip().upper()
                if tipo_comp != tipo_norm:
                    continue

            filtered.append(r)

        return filtered

    def build_email_content(
        self,
        contact_name: str,
        locais: List[str],
        error_records: List[Dict[str, Any]],
        dias_uteis: int = 3,
        data_ref: str = "",
        tipo_filtro: Optional[str] = "TODOS",
    ) -> Tuple[str, str, str]:
        """
        Gera o assunto, corpo em texto puro e corpo formatado em HTML.
        Mensagem obrigatória:
        "(Bom dia ou boa tarde a depender do horário), (Nome do contato) segue lista de erros de apontamento dos próximos x dias."
        Separa os componentes entre Produzidos (P) e Comprados (C).
        """
        saudacao = self.get_greeting()
        nome = contact_name.strip()
        locais_str = ", ".join(sorted(locais)) if locais else "Geral"
        data_ref_str = f" (Ref: {data_ref})" if data_ref else ""
        tipo_norm = str(tipo_filtro or "TODOS").strip().upper()

        tipo_sufixo = ""
        if tipo_norm == "P":
            tipo_sufixo = " [Produzidos]"
        elif tipo_norm == "C":
            tipo_sufixo = " [Comprados]"

        subject = f"Erros de Apontamento - {locais_str}{tipo_sufixo} - Próximos {dias_uteis} dias úteis"

        # Mensagem textual padrão conforme especificação
        frase_abertura = f"{saudacao}, {nome} segue lista de erros de apontamento dos próximos {dias_uteis} dias."

        # Separa os tipos de componentes: P (Produzidos) e C (Comprados)
        produzidos = [r for r in error_records if str(r.get("tipo_componente", "C")).strip().upper() == "P"]
        comprados = [r for r in error_records if str(r.get("tipo_componente", "C")).strip().upper() != "P"]

        # ----------------------------------------------------
        # Versão Plain Text
        # ----------------------------------------------------
        tipo_info = f" | Filtro Tipo: {tipo_norm}" if tipo_norm != "TODOS" else ""
        lines = [
            frase_abertura,
            "",
            f"Locais atribuídos: {locais_str}{data_ref_str}{tipo_info}",
            f"Total de divergências: {len(error_records)} (Produzidos: {len(produzidos)} | Comprados: {len(comprados)})",
            "-" * 95,
        ]

        if not error_records:
            lines.append("Nenhum erro de apontamento identificado para os seus locais nesta janela.")
        else:
            if produzidos:
                lines.append(f"\n=== COMPONENTES PRODUZIDOS (P) ({len(produzidos)} itens) ===")
                lines.append(
                    f"{'OP':<12} | {'Produto':<20} | {'Componente':<18} | {'Tipo':<4} | {'Local':<12} | {'Entrega':<10} | {'Déficit':<8}"
                )
                lines.append("-" * 90)
                for r in produzidos:
                    op = str(r.get("op", ""))[:12]
                    prod = str(r.get("produto_op", ""))[:20]
                    comp = str(r.get("codigo_componente", ""))[:18]
                    loc = str(r.get("local_producao", ""))[:12]
                    ent = str(r.get("data_entrega", ""))[:10]
                    defic = f"{float(r.get('deficit_saldo', 0)):.2f}"
                    lines.append(f"{op:<12} | {prod:<20} | {comp:<18} | {'P':<4} | {loc:<12} | {ent:<10} | {defic:<8}")

            if comprados:
                lines.append(f"\n=== COMPONENTES COMPRADOS (C) ({len(comprados)} itens) ===")
                lines.append(
                    f"{'OP':<12} | {'Produto':<20} | {'Componente':<18} | {'Tipo':<4} | {'Local':<12} | {'Entrega':<10} | {'Déficit':<8}"
                )
                lines.append("-" * 90)
                for r in comprados:
                    op = str(r.get("op", ""))[:12]
                    prod = str(r.get("produto_op", ""))[:20]
                    comp = str(r.get("codigo_componente", ""))[:18]
                    loc = str(r.get("local_producao", ""))[:12]
                    ent = str(r.get("data_entrega", ""))[:10]
                    defic = f"{float(r.get('deficit_saldo', 0)):.2f}"
                    lines.append(f"{op:<12} | {prod:<20} | {comp:<18} | {'C':<4} | {loc:<12} | {ent:<10} | {defic:<8}")

        plain_text = "\n".join(lines)

        # ----------------------------------------------------
        # Versão HTML com tabelas separadas por Tipo (P e C)
        # ----------------------------------------------------
        def _render_table_rows(records_list: List[Dict[str, Any]]) -> str:
            rows_html = ""
            for r in records_list:
                op_val = html.escape(str(r.get("op", "")))
                prod_val = html.escape(str(r.get("produto_op", "") or "-"))
                comp_code = html.escape(str(r.get("codigo_componente", "")))
                comp_desc = html.escape(str(r.get("descricao_componente", "")))
                tipo_val = html.escape(str(r.get("tipo_componente", "C")).upper())
                is_p = tipo_val == "P"
                tipo_badge = f'<span style="background-color: {"#EFF6FF" if is_p else "#FEF3C7"}; color: {"#1D4ED8" if is_p else "#B45309"}; border: 1px solid {"#BFDBFE" if is_p else "#FDE68A"}; padding: 1px 6px; border-radius: 3px; font-weight: bold; font-size: 10px;">{tipo_val}</span>'
                loc_val = html.escape(str(r.get("local_producao", "")))
                ent_val = html.escape(str(r.get("data_entrega", "")))
                deficit = f"{float(r.get('deficit_saldo', 0)):.2f}"

                rows_html += f"""
                <tr>
                    <td style="border: 1px solid #ccc; padding: 6px 8px; font-family: monospace; font-weight: bold;">{op_val}</td>
                    <td style="border: 1px solid #ccc; padding: 6px 8px;">{prod_val}</td>
                    <td style="border: 1px solid #ccc; padding: 6px 8px;">
                        <strong>{comp_code}</strong> - {comp_desc}
                    </td>
                    <td style="border: 1px solid #ccc; padding: 6px 8px; text-align: center;">{tipo_badge}</td>
                    <td style="border: 1px solid #ccc; padding: 6px 8px;">{loc_val}</td>
                    <td style="border: 1px solid #ccc; padding: 6px 8px; font-family: monospace;">{ent_val}</td>
                    <td style="border: 1px solid #ccc; padding: 6px 8px; text-align: right; color: #b91c1c; font-weight: bold;">-{deficit}</td>
                </tr>
                """
            return rows_html

        def _render_table_block(title: str, records_list: List[Dict[str, Any]], color: str, bg_tint: str) -> str:
            if not records_list:
                return ""
            return f"""
            <div style="margin-top: 18px; margin-bottom: 6px; font-size: 13px; font-weight: bold; color: {color};">
                <span style="display: inline-block; width: 8px; height: 8px; background-color: {color}; border-radius: 50%; margin-right: 6px;"></span>
                {title} ({len(records_list)} item(ns))
            </div>
            <table style="border-collapse: collapse; width: 100%; border: 1px solid #ccc; font-size: 12px; margin-bottom: 18px;">
                <thead>
                    <tr style="background-color: {bg_tint};">
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: left;">OP</th>
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: left;">Produto</th>
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: left;">Componente</th>
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: center;">Tipo</th>
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: left;">Local</th>
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: left;">Entrega</th>
                        <th style="border: 1px solid #ccc; padding: 6px 8px; text-align: right;">Déficit</th>
                    </tr>
                </thead>
                <tbody>
                    {_render_table_rows(records_list)}
                </tbody>
            </table>
            """

        tables_html = ""
        if not error_records:
            tables_html = """
            <table style="border-collapse: collapse; width: 100%; border: 1px solid #ccc; font-size: 12px;">
                <tr>
                    <td style="border: 1px solid #ccc; padding: 14px; text-align: center; color: #2e7d32;">
                        Nenhum erro de apontamento identificado para os seus locais nesta análise.
                    </td>
                </tr>
            </table>
            """
        else:
            if produzidos:
                tables_html += _render_table_block(
                    "Componentes Produzidos (P)",
                    produzidos,
                    color="#1D4ED8",
                    bg_tint="#F0F7FF",
                )
            if comprados:
                tables_html += _render_table_block(
                    "Componentes Comprados (C)",
                    comprados,
                    color="#B45309",
                    bg_tint="#FFFBEB",
                )

        tipo_badge_summary = ""
        if tipo_norm != "TODOS":
            tipo_label = "Apenas Produzidos (P)" if tipo_norm == "P" else "Apenas Comprados (C)"
            tipo_badge_summary = f'<div style="margin-bottom: 3px;"><strong>Filtro de Tipo:</strong> <span style="color: #374151;">{tipo_label}</span></div>'

        html_body = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <title>{html.escape(subject)}</title>
</head>
<body style="font-family: Arial, Helvetica, sans-serif; font-size: 13px; color: #222; margin: 15px; padding: 0;">
    <p style="font-size: 14px; margin: 0 0 14px 0; color: #111;">
        {frase_abertura}
    </p>

    <!-- Resumo dos Locais e Divergências (sem cabeçalho complexo) -->
    <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-left: 4px solid #C49A45; border-radius: 2px; padding: 10px 14px; margin-bottom: 16px; font-size: 12px;">
        <div style="margin-bottom: 3px;"><strong>Locais de Produção:</strong> <span style="color: #374151;">{html.escape(locais_str)}</span></div>
        <div style="margin-bottom: 3px;"><strong>Janela Considerada:</strong> <span style="color: #374151;">Próximos {dias_uteis} dias úteis{data_ref_str}</span></div>
        {tipo_badge_summary}
        <div><strong>Total de Erros de Apontamento:</strong> <span style="color: {'#B91C1C' if error_records else '#059669'}; font-weight: bold;">{len(error_records)} divergência(s)</span> (Produzidos: {len(produzidos)} | Comprados: {len(comprados)})</div>
    </div>

    {tables_html}
</body>
</html>"""

        return subject, plain_text, html_body

    def resolve_imap_settings(self, imap_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Resolve configurações IMAP combinando settings (.env), provedor dinâmico e override explícito.
        Se imap_host ficar vazio e SMTP_HOST iniciar com 'smtp.', deriva automaticamente 'imap.<dominio>'.
        """
        provider_cfg: Dict[str, Any] = {}
        if self._imap_config_provider is not None:
            try:
                provider_cfg = self._imap_config_provider() or {}
            except Exception:
                provider_cfg = {}

        merged: Dict[str, Any] = {
            "save_copy_to_sent": settings.IMAP_SAVE_SENT,
            "imap_host": settings.IMAP_HOST,
            "imap_port": settings.IMAP_PORT,
            "imap_use_ssl": settings.IMAP_USE_SSL,
            "imap_user": settings.IMAP_USER,
            "imap_password": settings.IMAP_PASSWORD,
            "imap_sent_folder": settings.IMAP_SENT_FOLDER,
        }

        for src in (provider_cfg, imap_override or {}):
            for key in merged:
                if key in src and src[key] is not None:
                    # Para strings, só sobrescreve se vier não-vazia ou se o override definiu explicitamente
                    if isinstance(src[key], str):
                        if src[key].strip() or src is (imap_override or {}) and key in src:
                            merged[key] = src[key].strip()
                    else:
                        merged[key] = src[key]

        host = str(merged.get("imap_host") or "").strip()
        if not host:
            smtp_host = str(settings.SMTP_HOST or "").strip()
            if smtp_host.lower().startswith("smtp.") and len(smtp_host) > 5:
                host = "imap." + smtp_host[5:]
        merged["imap_host"] = host

        user = str(merged.get("imap_user") or "").strip() or str(settings.SMTP_USER or "").strip()
        password = str(merged.get("imap_password") or "") or str(settings.SMTP_PASSWORD or "")
        merged["imap_user"] = user
        merged["imap_password"] = password
        merged["imap_port"] = int(merged.get("imap_port") or 993)
        merged["imap_use_ssl"] = bool(merged.get("imap_use_ssl", True))
        merged["save_copy_to_sent"] = bool(merged.get("save_copy_to_sent", True))
        merged["imap_sent_folder"] = str(merged.get("imap_sent_folder") or "").strip()
        return merged

    @staticmethod
    def _parse_imap_list_line(line: Any) -> Optional[Tuple[str, str, str]]:
        """Extrai (flags, delimiter, mailbox_name) de uma linha de resposta IMAP LIST."""
        if not line:
            return None
        text = line.decode("utf-8", errors="replace") if isinstance(line, (bytes, bytearray)) else str(line)
        match = re.match(r'^\(([^)]*)\)\s+(?:"([^"]*)"|NIL)\s+(.+)$', text.strip())
        if not match:
            return None
        flags, delimiter, raw_name = match.groups()
        name = raw_name.strip()
        if len(name) >= 2 and name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        return flags, (delimiter or "/"), name

    @staticmethod
    def _quote_imap_mailbox(folder: str) -> str:
        """Coloca o nome da pasta entre aspas caso contenha espaços."""
        clean = folder.strip()
        if clean.startswith('"') and clean.endswith('"'):
            return clean
        if " " in clean or any(ch in clean for ch in ["(", ")", "{", "}", "%", "*"]):
            escaped = clean.replace("\\", "\\\\").replace('"', '\\"')
            return f'"{escaped}"'
        return clean

    def _detect_sent_folder(self, imap_conn: Any, preferred_folder: str = "") -> Tuple[str, List[str]]:
        """
        Identifica a pasta de enviados via RFC 6154 (\\Sent) ou heurística de nomes comuns.
        """
        parsed_entries: List[Tuple[str, str, str]] = []
        folders: List[str] = []
        try:
            typ, data = imap_conn.list()
            if typ == "OK" and data:
                for row in data:
                    parsed = self._parse_imap_list_line(row)
                    if parsed:
                        parsed_entries.append(parsed)
                        folders.append(parsed[2])
        except Exception:
            pass

        pref = (preferred_folder or "").strip()
        if pref:
            pref_lower = pref.lower()
            for _, _, name in parsed_entries:
                if name.lower() == pref_lower:
                    return name, folders
            return pref, folders

        # 1. Prioridade máxima: flag RFC 6154 \Sent
        for flags, _, name in parsed_entries:
            if re.search(r"\\sent\b", flags, re.IGNORECASE):
                return name, folders

        # 2. Heurística por nome completo ou nome folha (após delimitador)
        for candidate in self._SENT_FOLDER_CANDIDATES:
            for _, delimiter, name in parsed_entries:
                leaf = name.split(delimiter)[-1].strip().lower() if delimiter else name.lower()
                if name.lower() == candidate or leaf == candidate:
                    return name, folders

        return "Sent", folders

    def _open_imap_connection(self, cfg: Dict[str, Any]) -> Any:
        host = cfg["imap_host"]
        port = int(cfg["imap_port"])
        use_ssl = bool(cfg["imap_use_ssl"])
        if use_ssl:
            return imaplib.IMAP4_SSL(host, port, timeout=15)
        conn = imaplib.IMAP4(host, port, timeout=15)
        try:
            conn.starttls()
        except Exception:
            pass
        return conn

    def save_message_to_sent(
        self,
        raw_bytes: bytes,
        imap_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Salva uma cópia RFC 2822 do e-mail enviado na pasta Enviados via IMAP APPEND.
        """
        cfg = self.resolve_imap_settings(imap_override)
        if not cfg["save_copy_to_sent"]:
            return {
                "saved": False,
                "folder": None,
                "status": "DISABLED",
                "message": "Cópia na pasta Enviados desativada.",
            }

        if not cfg["imap_host"] or not cfg["imap_user"] or not cfg["imap_password"]:
            return {
                "saved": False,
                "folder": None,
                "status": "FAILED",
                "message": "Configuração IMAP incompleta (host/usuário/senha).",
            }

        conn = None
        try:
            conn = self._open_imap_connection(cfg)
            conn.login(cfg["imap_user"], cfg["imap_password"])
            folder, _ = self._detect_sent_folder(conn, cfg["imap_sent_folder"])
            folder_arg = self._quote_imap_mailbox(folder)
            typ, resp = conn.append(
                folder_arg,
                "(\\Seen)",
                imaplib.Time2Internaldate(time.time()),
                raw_bytes,
            )
            if typ == "OK":
                return {
                    "saved": True,
                    "folder": folder,
                    "status": "SAVED",
                    "message": f"Cópia salva em '{folder}'.",
                }
            return {
                "saved": False,
                "folder": folder,
                "status": "FAILED",
                "message": f"IMAP APPEND retornou '{typ}': {resp}",
            }
        except Exception as e:
            return {
                "saved": False,
                "folder": cfg["imap_sent_folder"] or None,
                "status": "FAILED",
                "message": f"Falha ao salvar cópia na pasta Enviados ({cfg['imap_host']}:{cfg['imap_port']}): {str(e)}",
            }
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass

    def test_imap_connection(self, imap_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Testa autenticação IMAP e detecta a pasta de enviados do servidor.
        """
        cfg = self.resolve_imap_settings(imap_override)
        if not cfg["imap_host"] or not cfg["imap_user"] or not cfg["imap_password"]:
            return {
                "ok": False,
                "host": cfg["imap_host"],
                "port": cfg["imap_port"],
                "user": cfg["imap_user"],
                "detected_sent_folder": None,
                "available_folders": [],
                "message": "Configuração IMAP incompleta: informe host, usuário e senha (ou configure SMTP no .env).",
            }

        conn = None
        try:
            conn = self._open_imap_connection(cfg)
            conn.login(cfg["imap_user"], cfg["imap_password"])
            detected, folders = self._detect_sent_folder(conn, cfg["imap_sent_folder"])
            return {
                "ok": True,
                "host": cfg["imap_host"],
                "port": cfg["imap_port"],
                "user": cfg["imap_user"],
                "detected_sent_folder": detected,
                "available_folders": folders,
                "message": f"Conexão IMAP autenticada. Pasta de enviados detectada: '{detected}'.",
            }
        except Exception as e:
            return {
                "ok": False,
                "host": cfg["imap_host"],
                "port": cfg["imap_port"],
                "user": cfg["imap_user"],
                "detected_sent_folder": None,
                "available_folders": [],
                "message": f"Falha na conexão IMAP ({cfg['imap_host']}:{cfg['imap_port']}): {str(e)}",
            }
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass

    def send_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str,
        save_to_sent: Optional[bool] = None,
        imap_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Envia e-mail via servidor SMTP (com cópia opcional na pasta Enviados via IMAP)
        ou simula e registra em arquivo se SMTP não estiver configurado.
        """
        now_iso = datetime.now().isoformat()
        log_record: Dict[str, Any] = {
            "timestamp": now_iso,
            "to": to_email,
            "subject": subject,
            "status": "PENDING",
            "message": "",
            "saved_to_sent": False,
            "sent_folder": None,
            "sent_copy_status": None,
        }

        # Modo Simulação (caso SMTP não esteja configurado ou contenha credenciais de exemplo)
        is_simulation = bool(
            not settings.SMTP_HOST
            or settings.SMTP_SIMULATION_MODE
            or not settings.SMTP_HOST.strip()
            or settings.SMTP_USER in ["", "seu_email@gmail.com"]
            or settings.SMTP_PASSWORD in ["", "sua_senha_de_aplicativo_aqui"]
        )

        if is_simulation:
            log_record["status"] = "SIMULATED"
            log_record["sent_copy_status"] = "SIMULATED"
            log_record["message"] = (
                f"E-mail compilado com sucesso e simulado para {to_email}. "
                "Para envio em rede corporativa, configure SMTP_HOST no backend."
            )
            self._log_sent_email(log_record)
            return {
                "status": "SIMULATED",
                "message": log_record["message"],
                "timestamp": now_iso,
                "saved_to_sent": False,
                "sent_folder": None,
                "sent_copy_status": "SIMULATED",
            }

        # Disparo Real SMTP
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = settings.SMTP_FROM
            msg["To"] = to_email
            msg["Date"] = formatdate(localtime=True)
            msg["Message-ID"] = make_msgid()

            part1 = MIMEText(text_content, "plain", "utf-8")
            part2 = MIMEText(html_content, "html", "utf-8")
            msg.attach(part1)
            msg.attach(part2)
            raw_bytes = msg.as_bytes()

            if settings.SMTP_PORT == 465:
                server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
            else:
                server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
                if settings.SMTP_USE_TLS:
                    server.starttls()

            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)

            server.sendmail(settings.SMTP_FROM, [to_email], raw_bytes)
            server.quit()

            resolved_imap = self.resolve_imap_settings(imap_override)
            should_save_sent = (
                bool(save_to_sent)
                if save_to_sent is not None
                else bool(resolved_imap.get("save_copy_to_sent", True))
            )

            saved_to_sent = False
            sent_folder: Optional[str] = None
            sent_copy_status = "DISABLED"
            base_msg = f"E-mail disparado com sucesso para {to_email}."

            if should_save_sent:
                imap_res = self.save_message_to_sent(raw_bytes, imap_override=imap_override)
                saved_to_sent = bool(imap_res.get("saved"))
                sent_folder = imap_res.get("folder")
                sent_copy_status = str(imap_res.get("status") or "FAILED")
                if saved_to_sent:
                    base_msg += f" Cópia salva em '{sent_folder}'."
                else:
                    base_msg += f" Aviso IMAP: {imap_res.get('message', 'falha ao salvar cópia em Enviados.')}"

            log_record["status"] = "SENT"
            log_record["message"] = base_msg
            log_record["saved_to_sent"] = saved_to_sent
            log_record["sent_folder"] = sent_folder
            log_record["sent_copy_status"] = sent_copy_status
            self._log_sent_email(log_record)

            return {
                "status": "SENT",
                "message": base_msg,
                "timestamp": now_iso,
                "saved_to_sent": saved_to_sent,
                "sent_folder": sent_folder,
                "sent_copy_status": sent_copy_status,
            }
        except Exception as e:
            err_msg = f"Falha no envio via SMTP ({settings.SMTP_HOST}:{settings.SMTP_PORT}): {str(e)}"
            log_record["status"] = "FAILED"
            log_record["message"] = err_msg
            self._log_sent_email(log_record)
            return {
                "status": "FAILED",
                "message": err_msg,
                "timestamp": now_iso,
                "saved_to_sent": False,
                "sent_folder": None,
                "sent_copy_status": None,
            }

    def _invoke_send_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str,
        save_to_sent: Optional[bool] = None,
        imap_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Chama send_email preservando compatibilidade com mocks de 4 argumentos nos testes."""
        if save_to_sent is None and imap_override is None:
            return self.send_email(
                to_email=to_email,
                subject=subject,
                text_content=text_content,
                html_content=html_content,
            )
        return self.send_email(
            to_email=to_email,
            subject=subject,
            text_content=text_content,
            html_content=html_content,
            save_to_sent=save_to_sent,
            imap_override=imap_override,
        )

    def dispatch_for_contacts(
        self,
        execution_id: Optional[str] = None,
        contact_ids: Optional[List[str]] = None,
        send_all_with_errors: bool = False,
        tipo_filtro: Optional[str] = "TODOS",
        selected_record_ids: Optional[List[str]] = None,
        selected_records: Optional[List[Dict[str, Any]]] = None,
        target_email: Optional[str] = None,
        target_name: Optional[str] = None,
        only_with_errors: bool = False,
        save_to_sent: Optional[bool] = None,
        imap_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Compila e despacha e-mails com suporte a:
        1. Envio avulso de linhas para um e-mail específico (target_email) -> Envia estritamente para ele.
        2. Envio de linhas selecionadas para os responsáveis vinculados pelos locais de produção.
        3. Envio padrão filtrado por contatos ou para todos que tenham erros.
        Permite filtrar os tipos de componentes ('TODOS', 'C', 'P').
        """
        all_contacts = contacts_service.list_contacts()
        records, dias_uteis, data_ref = self.get_execution_data(execution_id)
        tipo_norm = str(tipo_filtro or "TODOS").strip().upper()

        # Determina o universo de registros: se o frontend enviou as linhas completas selecionadas, usa-as
        if selected_records:
            records = selected_records
        elif selected_record_ids:
            selected_set = set(selected_record_ids)
            records = [r for r in records if r.get("id") in selected_set]

        # ------------------------------------------------------------------
        # Caso 1: Enviar linhas para um e-mail específico (target_email)
        # ------------------------------------------------------------------
        if target_email and target_email.strip():
            dest_email = target_email.strip()
            dest_name = (target_name or "").strip() or "Prezado(a)"

            # Aplica filtro de tipo
            target_records = records
            if tipo_norm in ["C", "P"]:
                target_records = [
                    r for r in target_records if str(r.get("tipo_componente", "C")).strip().upper() == tipo_norm
                ]

            locais_set = {str(r.get("local_producao", "")).strip().upper() for r in target_records if r.get("local_producao")}
            locais_list = sorted(list(locais_set)) or ["Geral"]

            subject, plain_text, html_body = self.build_email_content(
                contact_name=dest_name,
                locais=locais_list,
                error_records=target_records,
                dias_uteis=dias_uteis,
                data_ref=data_ref,
                tipo_filtro=tipo_norm,
            )

            send_res = self._invoke_send_email(
                to_email=dest_email,
                subject=subject,
                text_content=plain_text,
                html_content=html_body,
                save_to_sent=save_to_sent,
                imap_override=imap_override,
            )

            is_ok = send_res.get("status") in ["SENT", "SIMULATED"]
            saved_ok = bool(send_res.get("saved_to_sent"))
            result_item = {
                "contact_id": "custom_recipient",
                "contact_name": dest_name,
                "email": dest_email,
                "locais": locais_list,
                "total_erros": len(target_records),
                "status": send_res.get("status"),
                "message": send_res.get("message"),
                "saved_to_sent": saved_ok,
                "sent_folder": send_res.get("sent_folder"),
                "sent_copy_status": send_res.get("sent_copy_status"),
            }

            return {
                "execution_id": execution_id or "latest",
                "dias_uteis": dias_uteis,
                "data_ref": data_ref,
                "total_processed": 1,
                "total_sent": 1 if is_ok else 0,
                "total_saved_to_sent": 1 if saved_ok else 0,
                "results": [result_item],
            }

        # ------------------------------------------------------------------
        # Caso 2: Linhas marcadas para os responsáveis vinculados pelo local
        # ------------------------------------------------------------------
        if selected_records or selected_record_ids:
            # Envia apenas para os contatos cujos locais contêm alguma das linhas marcadas
            results = []
            sent_count = 0
            saved_count = 0

            # Mapeia quais contatos receberão quais linhas marcadas
            for contact in all_contacts:
                c_id = contact.get("id", "")
                c_name = contact.get("nome", "")
                c_email = contact.get("email", "")
                locais = contact.get("locais", [])

                contact_errors = self.filter_errors_for_contact(records, locais, tipo_filtro=tipo_norm)
                if not contact_errors:
                    continue

                subject, plain_text, html_body = self.build_email_content(
                    contact_name=c_name,
                    locais=locais,
                    error_records=contact_errors,
                    dias_uteis=dias_uteis,
                    data_ref=data_ref,
                    tipo_filtro=tipo_norm,
                )

                send_res = self._invoke_send_email(
                    to_email=c_email,
                    subject=subject,
                    text_content=plain_text,
                    html_content=html_body,
                    save_to_sent=save_to_sent,
                    imap_override=imap_override,
                )

                is_ok = send_res.get("status") in ["SENT", "SIMULATED"]
                saved_ok = bool(send_res.get("saved_to_sent"))
                if is_ok:
                    sent_count += 1
                if saved_ok:
                    saved_count += 1

                results.append({
                    "contact_id": c_id,
                    "contact_name": c_name,
                    "email": c_email,
                    "locais": locais,
                    "total_erros": len(contact_errors),
                    "status": send_res.get("status"),
                    "message": send_res.get("message"),
                    "saved_to_sent": saved_ok,
                    "sent_folder": send_res.get("sent_folder"),
                    "sent_copy_status": send_res.get("sent_copy_status"),
                })

            return {
                "execution_id": execution_id or "latest",
                "dias_uteis": dias_uteis,
                "data_ref": data_ref,
                "total_processed": len(results),
                "total_sent": sent_count,
                "total_saved_to_sent": saved_count,
                "results": results,
            }

        # ------------------------------------------------------------------
        # Caso 3: Envio padrão da tela de e-mails ou do agendador
        # ------------------------------------------------------------------
        if contact_ids:
            target_set = set(contact_ids)
            target_contacts = [c for c in all_contacts if c.get("id") in target_set]
        else:
            target_contacts = all_contacts

        skip_without_errors = bool(send_all_with_errors or only_with_errors)
        results = []
        sent_count = 0
        saved_count = 0

        for contact in target_contacts:
            c_id = contact.get("id", "")
            c_name = contact.get("nome", "")
            c_email = contact.get("email", "")
            locais = contact.get("locais", [])

            contact_errors = self.filter_errors_for_contact(records, locais, tipo_filtro=tipo_norm)

            # Se configurado para enviar apenas para quem tem erro e este não tem, pula
            if skip_without_errors and not contact_errors:
                results.append({
                    "contact_id": c_id,
                    "contact_name": c_name,
                    "email": c_email,
                    "locais": locais,
                    "total_erros": 0,
                    "status": "SKIPPED_NO_ERRORS",
                    "message": "Nenhum erro de apontamento para os locais atribuídos.",
                    "saved_to_sent": False,
                    "sent_folder": None,
                    "sent_copy_status": None,
                })
                continue

            subject, plain_text, html_body = self.build_email_content(
                contact_name=c_name,
                locais=locais,
                error_records=contact_errors,
                dias_uteis=dias_uteis,
                data_ref=data_ref,
                tipo_filtro=tipo_norm,
            )

            send_res = self._invoke_send_email(
                to_email=c_email,
                subject=subject,
                text_content=plain_text,
                html_content=html_body,
                save_to_sent=save_to_sent,
                imap_override=imap_override,
            )

            is_ok = send_res.get("status") in ["SENT", "SIMULATED"]
            saved_ok = bool(send_res.get("saved_to_sent"))
            if is_ok:
                sent_count += 1
            if saved_ok:
                saved_count += 1

            results.append({
                "contact_id": c_id,
                "contact_name": c_name,
                "email": c_email,
                "locais": locais,
                "total_erros": len(contact_errors),
                "status": send_res.get("status"),
                "message": send_res.get("message"),
                "saved_to_sent": saved_ok,
                "sent_folder": send_res.get("sent_folder"),
                "sent_copy_status": send_res.get("sent_copy_status"),
            })

        return {
            "execution_id": execution_id or "latest",
            "dias_uteis": dias_uteis,
            "data_ref": data_ref,
            "total_processed": len(target_contacts),
            "total_sent": sent_count,
            "total_saved_to_sent": saved_count,
            "results": results,
        }


email_service = EmailService()
