import imaplib
import smtplib
from email import message_from_bytes
from unittest.mock import MagicMock

from backend.app.core.config import settings
from backend.app.services.email_service import EmailService


def test_resolve_imap_host_auto_derivation(monkeypatch):
    svc = EmailService()
    svc.set_imap_config_provider(None)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.claramail.com.br")
    monkeypatch.setattr(settings, "SMTP_USER", "pcp@lider.design")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "segredo123")
    monkeypatch.setattr(settings, "IMAP_HOST", "")
    monkeypatch.setattr(settings, "IMAP_USER", "")
    monkeypatch.setattr(settings, "IMAP_PASSWORD", "")

    cfg = svc.resolve_imap_settings()
    assert cfg["imap_host"] == "imap.claramail.com.br"
    assert cfg["imap_user"] == "pcp@lider.design"
    assert cfg["imap_password"] == "segredo123"

    cfg_override = svc.resolve_imap_settings({"imap_host": "mail.custom.com.br"})
    assert cfg_override["imap_host"] == "mail.custom.com.br"


def test_detect_sent_folder_by_rfc6154_flag_and_fallback():
    svc = EmailService()

    # 1. RFC 6154 \Sent tem prioridade absoluta
    conn_flag = MagicMock()
    conn_flag.list.return_value = (
        "OK",
        [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\Sent) "/" "INBOX.Enviados"',
            b'(\\HasNoChildren) "/" "Sent"',
        ],
    )
    folder, all_folders = svc._detect_sent_folder(conn_flag)
    assert folder == "INBOX.Enviados"
    assert "INBOX" in all_folders

    # 2. Fallback por nome quando não há flag \Sent
    conn_name = MagicMock()
    conn_name.list.return_value = (
        "OK",
        [
            b'(\\HasNoChildren) "." "INBOX"',
            b'(\\HasNoChildren) "." "INBOX.Sent Items"',
        ],
    )
    folder2, _ = svc._detect_sent_folder(conn_name)
    assert folder2 == "INBOX.Sent Items"

    # 3. Pasta preferida manual (correspondência exata case-insensitive)
    folder3, _ = svc._detect_sent_folder(conn_name, preferred_folder="inbox.sent items")
    assert folder3 == "INBOX.Sent Items"


def test_send_email_real_smtp_and_imap_append(monkeypatch, tmp_path):
    svc = EmailService()
    svc.sent_file = tmp_path / "sent_emails.json"
    svc.set_imap_config_provider(None)

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.claramail.com.br")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USER", "felipe@lider.design")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "senha_smtp")
    monkeypatch.setattr(settings, "SMTP_FROM", "felipe@lider.design")
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)
    monkeypatch.setattr(settings, "SMTP_SIMULATION_MODE", False)
    monkeypatch.setattr(settings, "IMAP_HOST", "")
    monkeypatch.setattr(settings, "IMAP_SAVE_SENT", True)
    monkeypatch.setattr(settings, "IMAP_SENT_FOLDER", "")

    mock_smtp = MagicMock()
    monkeypatch.setattr(smtplib, "SMTP", lambda host, port, timeout=15: mock_smtp)

    appended_calls = []

    class FakeImapSsl:
        def __init__(self, host, port, timeout=15):
            self.host = host
            self.port = port

        def login(self, user, pwd):
            return ("OK", [b"Logged in"])

        def list(self):
            return ("OK", [b'(\\HasNoChildren \\Sent) "/" "Sent Items"'])

        def append(self, mailbox, flags, date_time, message):
            appended_calls.append((mailbox, flags, message))
            return ("OK", [b"[APPENDUID 1 42]"])

        def logout(self):
            return ("BYE", [b"Logging out"])

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeImapSsl)

    res = svc.send_email(
        to_email="destino@lider.design",
        subject="Teste Apontamento",
        text_content="Texto simples",
        html_content="<p>Texto HTML</p>",
    )

    assert res["status"] == "SENT"
    assert res["saved_to_sent"] is True
    assert res["sent_folder"] == "Sent Items"
    assert res["sent_copy_status"] == "SAVED"
    assert mock_smtp.sendmail.called
    assert len(appended_calls) == 1

    mailbox, flags, raw_bytes = appended_calls[0]
    assert mailbox == '"Sent Items"'
    assert flags == "(\\Seen)"
    parsed = message_from_bytes(raw_bytes)
    assert parsed["Subject"] == "Teste Apontamento"
    assert parsed["Date"] is not None
    assert parsed["Message-ID"] is not None


def test_send_email_smtp_ok_when_imap_fails(monkeypatch, tmp_path):
    svc = EmailService()
    svc.sent_file = tmp_path / "sent_emails.json"
    svc.set_imap_config_provider(None)

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.claramail.com.br")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USER", "felipe@lider.design")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "senha_smtp")
    monkeypatch.setattr(settings, "SMTP_FROM", "felipe@lider.design")
    monkeypatch.setattr(settings, "SMTP_SIMULATION_MODE", False)

    mock_smtp = MagicMock()
    monkeypatch.setattr(smtplib, "SMTP", lambda host, port, timeout=15: mock_smtp)

    def _fail_imap(*args, **kwargs):
        raise RuntimeError("Conexão IMAP recusada")

    monkeypatch.setattr(imaplib, "IMAP4_SSL", _fail_imap)

    res = svc.send_email(
        to_email="destino@lider.design",
        subject="Teste Resiliência",
        text_content="Corpo",
        html_content="<p>Corpo</p>",
        save_to_sent=True,
    )

    assert res["status"] == "SENT"
    assert res["saved_to_sent"] is False
    assert res["sent_copy_status"] == "FAILED"
    assert "Aviso IMAP" in res["message"]


def test_imap_connection_probe(monkeypatch):
    svc = EmailService()
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.claramail.com.br")
    monkeypatch.setattr(settings, "SMTP_USER", "felipe@lider.design")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "senha_smtp")

    class FakeImapSsl:
        def __init__(self, host, port, timeout=15):
            pass

        def login(self, user, pwd):
            return ("OK", [])

        def list(self):
            return (
                "OK",
                [
                    b'(\\HasNoChildren) "/" "INBOX"',
                    b'(\\HasNoChildren \\Sent) "/" "Enviados"',
                ],
            )

        def logout(self):
            return ("BYE", [])

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeImapSsl)

    res = svc.test_imap_connection()
    assert res["ok"] is True
    assert res["host"] == "imap.claramail.com.br"
    assert res["detected_sent_folder"] == "Enviados"
    assert "Enviados" in res["available_folders"]
