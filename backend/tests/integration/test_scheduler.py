import asyncio
import json
import tempfile
from datetime import datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app.engine.orchestrator import orchestrator
from backend.app.engine.serializer import serialize_results
from backend.app.services.contacts_service import ContactsService
from backend.app.services.email_service import email_service
from backend.app.services.scheduler_service import scheduler_service
from backend.main import app


client = TestClient(app)


@pytest.fixture
def isolated_contacts(monkeypatch):
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        temp_path = tf.name

    test_service = ContactsService(file_path=temp_path)
    import backend.app.api.contacts as api_c
    import backend.app.services.contacts_service as cs_module
    import backend.app.services.email_service as s_email

    monkeypatch.setattr(cs_module, "contacts_service", test_service)
    monkeypatch.setattr(api_c, "contacts_service", test_service)
    monkeypatch.setattr(s_email, "contacts_service", test_service)
    yield test_service


def test_scheduler_credentials_encryption_and_masking():
    # Salva credenciais via API
    res = client.put(
        "/api/v1/scheduler/config",
        json={
            "enabled": True,
            "intranet_username": "pcp.robo",
            "intranet_password": "MinhaSenhaSuperSecreta!99",
            "imap": {
                "save_copy_to_sent": True,
                "imap_host": "imap.claramail.com.br",
                "imap_port": 993,
                "imap_use_ssl": True,
                "imap_sent_folder": "Enviados",
            },
        },
    )
    assert res.status_code == 200
    status_payload = res.json()
    assert status_payload["has_intranet_credentials"] is True
    assert status_payload["intranet_username"] == "pcp.robo"
    assert "MinhaSenhaSuperSecreta!99" not in json.dumps(status_payload)

    # Arquivo em disco não pode conter a senha em texto puro
    raw_disk = scheduler_service.config_file.read_text(encoding="utf-8")
    assert "MinhaSenhaSuperSecreta!99" not in raw_disk
    assert "enc:" in raw_disk

    # Descriptografia em memória devolve o valor exato
    creds = scheduler_service.get_decrypted_credentials()
    assert creds["username"] == "pcp.robo"
    assert creds["password"] == "MinhaSenhaSuperSecreta!99"

    # Atualização de flag sem reenviar senha preserva senha salva
    res2 = client.put(
        "/api/v1/scheduler/config",
        json={"enabled": False, "intranet_username": "pcp.robo"},
    )
    assert res2.status_code == 200
    assert res2.json()["enabled"] is False
    assert res2.json()["has_intranet_credentials"] is True
    assert scheduler_service.get_decrypted_credentials()["password"] == "MinhaSenhaSuperSecreta!99"

    # Limpar credenciais
    res3 = client.put("/api/v1/scheduler/config", json={"clear_credentials": True})
    assert res3.status_code == 200
    assert res3.json()["has_intranet_credentials"] is False


def test_scheduler_jobs_crud_and_validation():
    # Horário inválido -> 422
    bad_time = client.post(
        "/api/v1/scheduler/jobs",
        json={
            "nome": "Inválido",
            "horario": "25:99",
            "dias_semana": [0],
            "send_all_contacts": True,
        },
    )
    assert bad_time.status_code == 422

    # Sem contatos quando send_all_contacts=False -> 422
    bad_recipients = client.post(
        "/api/v1/scheduler/jobs",
        json={
            "nome": "Sem Destinatário",
            "horario": "08:00",
            "dias_semana": [0],
            "send_all_contacts": False,
            "contact_ids": [],
        },
    )
    assert bad_recipients.status_code == 422

    # Criação válida
    create_res = client.post(
        "/api/v1/scheduler/jobs",
        json={
            "nome": "Envio Matinal",
            "enabled": True,
            "horario": "07:30",
            "dias_semana": [0, 1, 2, 3, 4],
            "pular_feriados": True,
            "dias_uteis": 3,
            "tipo_filtro": "TODOS",
            "send_all_contacts": True,
            "only_with_errors": True,
        },
    )
    assert create_res.status_code == 201
    job = create_res.json()
    job_id = job["id"]
    assert job["horario"] == "07:30"
    assert job["next_run_at"] is not None

    # Toggle pausa e reativa
    tog_res = client.patch(f"/api/v1/scheduler/jobs/{job_id}/toggle", json={"enabled": False})
    assert tog_res.status_code == 200
    assert tog_res.json()["enabled"] is False
    assert tog_res.json()["next_run_at"] is None

    # Update horário
    upd_res = client.put(
        f"/api/v1/scheduler/jobs/{job_id}",
        json={
            "nome": "Envio Tarde",
            "enabled": True,
            "horario": "14:15",
            "dias_semana": [1, 3],
            "pular_feriados": False,
            "dias_uteis": 5,
            "tipo_filtro": "P",
            "send_all_contacts": True,
            "only_with_errors": True,
        },
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["horario"] == "14:15"
    assert upd_res.json()["tipo_filtro"] == "P"

    # Delete
    del_res = client.delete(f"/api/v1/scheduler/jobs/{job_id}")
    assert del_res.status_code == 204
    assert scheduler_service.get_job(job_id) is None


def test_scheduler_due_trigger_deduplication_and_holidays(monkeypatch):
    scheduler_service.update_config(
        enabled=True,
        intranet_username="u",
        intranet_password="p",
    )
    job = scheduler_service.create_job(
        {
            "nome": "Turno Manhã",
            "enabled": True,
            "horario": "08:00",
            "dias_semana": [1],  # Terça-feira (2026-12-01 é terça)
            "pular_feriados": True,
            "dias_uteis": 3,
            "tipo_filtro": "TODOS",
            "send_all_contacts": True,
            "contact_ids": [],
            "only_with_errors": True,
        }
    )

    triggered = []

    async def _fake_run_job(jid, trigger="SCHEDULED", data_ref_override=None):
        triggered.append((jid, trigger, data_ref_override))
        return {"status": "SUCCESS"}

    monkeypatch.setattr(scheduler_service, "run_job", _fake_run_job)

    async def _scenario():
        # 1. Horário exato na terça -> deve disparar
        dt_due = datetime(2026, 12, 1, 8, 0, 5)
        ids1 = await scheduler_service.check_and_trigger_due_jobs(now=dt_due, run_inline=True)
        assert ids1 == [job["id"]]
        assert len(triggered) == 1

        # 2. Segundo tick dentro do mesmo minuto -> deduplicado
        dt_same_min = datetime(2026, 12, 1, 8, 0, 35)
        ids2 = await scheduler_service.check_and_trigger_due_jobs(now=dt_same_min, run_inline=True)
        assert ids2 == []
        assert len(triggered) == 1

        # 3. Feriado na terça seguinte -> deve pular
        import backend.app.services.scheduler_service as ss_mod
        monkeypatch.setattr(ss_mod.calculation_engine, "load_feriados", lambda: {"2026-12-08"})
        dt_holiday = datetime(2026, 12, 8, 8, 0, 0)
        ids3 = await scheduler_service.check_and_trigger_due_jobs(now=dt_holiday, run_inline=True)
        assert ids3 == []

    asyncio.run(_scenario())


def test_scheduler_run_job_e2e_pipeline_and_emails(isolated_contacts, monkeypatch):
    c_err = isolated_contacts.create_contact("Resp Colchões", "colch@lider.design", ["COLCHOES"])
    c_ok = isolated_contacts.create_contact("Resp Vidros", "vidros@lider.design", ["VIDRACARIA"])

    scheduler_service.update_config(
        enabled=True,
        intranet_username="usuario.pcp",
        intranet_password="senha_intranet_123",
        imap={"save_copy_to_sent": True, "imap_sent_folder": "Enviados"},
    )
    job = scheduler_service.create_job(
        {
            "nome": "Rotina Diária",
            "enabled": True,
            "horario": "09:00",
            "dias_semana": [0, 1, 2, 3, 4],
            "pular_feriados": True,
            "dias_uteis": 3,
            "tipo_filtro": "TODOS",
            "send_all_contacts": True,
            "contact_ids": [],
            "only_with_errors": True,
        }
    )

    pipeline_calls = []

    async def _fake_run_stages(ctx, username, password, data_inicio, data_fim, dias_uteis=3, fabricas=None, debug=False):
        pipeline_calls.append({"username": username, "password": password, "data_fim": data_fim})
        df = pd.DataFrame([
            {
                "id": "1",
                "fabrica": "COLCHOES",
                "op": "OP-500",
                "produto_op": "COLCHAO MASTER",
                "local_producao": "COLCHOES",
                "codigo_componente": "ESP-01",
                "descricao_componente": "ESPUMA",
                "tipo_componente": "C",
                "baixa_automatica": True,
                "qtd_necessaria": 10.0,
                "saldo_inicial_local": 0.0,
                "saldo_remanescente": 0.0,
                "deficit_saldo": 10.0,
                "status_divergencia": "SALDO_ZERADO_NO_LOCAL",
                "severidade": "ALTA",
                "data_entrega": data_fim,
            }
        ])
        ctx.divergences_df = df
        ctx.final_response = serialize_results(
            execution_id=ctx.execution_id,
            divergences_df=df,
            total_ops_analisadas=1,
            total_componentes_baixa_auto=1,
            elapsed_seconds=0.5,
            dias_uteis=dias_uteis,
            data_referencia=data_fim,
        )
        ctx.state = "COMPLETED"
        ctx.progress_pct = 100

    monkeypatch.setattr(orchestrator, "_run_stages", _fake_run_stages)

    sent_calls = []

    def _capture_send(to_email, subject, text_content, html_content, **kwargs):
        sent_calls.append({"to": to_email, "subject": subject, "save_to_sent": kwargs.get("save_to_sent")})
        return {
            "status": "SENT",
            "message": f"Enviado para {to_email}",
            "saved_to_sent": True,
            "sent_folder": "Enviados",
            "sent_copy_status": "SAVED",
        }

    monkeypatch.setattr(email_service, "send_email", _capture_send)

    entry = asyncio.run(scheduler_service.run_job(job["id"], trigger="MANUAL", data_ref_override="2026-12-01"))
    assert entry["status"] == "SUCCESS"
    assert entry["total_erros_encontrados"] == 1
    assert entry["total_emails_sent"] == 1
    assert entry["total_saved_to_sent"] == 1
    assert len(pipeline_calls) == 1
    assert pipeline_calls[0]["username"] == "usuario.pcp"
    assert pipeline_calls[0]["password"] == "senha_intranet_123"
    assert len(sent_calls) == 1
    assert sent_calls[0]["to"] == "colch@lider.design"
    assert sent_calls[0]["save_to_sent"] is True

    # Verifica histórico via API
    hist_res = client.get("/api/v1/scheduler/history")
    assert hist_res.status_code == 200
    items = hist_res.json()["items"]
    assert len(items) == 1
    assert items[0]["run_id"] == entry["run_id"]

    # Se o pipeline falhar, NÃO deve enviar e-mails
    async def _fail_stages(ctx, **kwargs):
        ctx.state = "FAILED"
        ctx.error_message = "Credenciais inválidas"

    monkeypatch.setattr(orchestrator, "_run_stages", _fail_stages)
    sent_calls.clear()
    fail_entry = asyncio.run(scheduler_service.run_job(job["id"], trigger="SCHEDULED", data_ref_override="2026-12-01"))
    assert fail_entry["status"] == "FAILED"
    assert "Credenciais inválidas" in (fail_entry["error_message"] or "")
    assert len(sent_calls) == 0

    isolated_contacts.delete_contact(c_err["id"])
    isolated_contacts.delete_contact(c_ok["id"])
