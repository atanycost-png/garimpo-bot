from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


def quantidade(n, nome, plural=None):
    return f"{n} {nome if n == 1 else (plural or nome + 's')}"


def brl(v: float) -> str:
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


class Telegram:
    def __init__(self, session, token: str | None, chat_id: str | None):
        self.session, self.token, self.chat_id = session, token, chat_id

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    LIMITE = 4000  # o Telegram aceita até 4096 caracteres por mensagem

    def send(self, text: str) -> bool:
        if len(text) > self.LIMITE:
            partes, atual = [], ""
            for linha in text.split("\n"):
                if atual and len(atual) + len(linha) + 1 > self.LIMITE:
                    partes.append(atual)
                    atual = ""
                atual = f"{atual}\n{linha}" if atual else linha[: self.LIMITE]
            partes.append(atual)
            return all([self.send(parte) for parte in partes])
        if not self.enabled:
            log.warning("Telegram desativado (falta TELEGRAM_TOKEN/TELEGRAM_CHAT_ID no .env). Mensagem:\n%s", text)
            return False
        try:
            resp = self.session.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                json={"chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
                      "disable_web_page_preview": True},
                timeout=20, allow_redirects=False,
            )
        except requests.RequestException as exc:
            log.warning("Falha de transporte no Telegram (%s)", type(exc).__name__)
            return False
        if not resp.ok or resp.is_redirect is True:
            log.error("Falha no Telegram (HTTP %s)", resp.status_code)
            return False
        return True
