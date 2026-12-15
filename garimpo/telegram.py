from __future__ import annotations

import logging
import html
import re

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

    @classmethod
    def partes(cls, text: str) -> list[str]:
        if len(text) <= cls.LIMITE:
            return [text]
        partes, atual = [], ""
        for linha in text.split("\n"):
            if atual and len(atual) + len(linha) + 1 > cls.LIMITE:
                partes.append(atual)
                atual = ""
            if len(linha) > cls.LIMITE:
                # As marcações geradas pelo bot fecham na própria linha.
                # Em linhas excepcionais preserve texto e URL sem cortar entidades.
                linha = re.sub(r'<a href="([^"]*)">(.*?)</a>', r'\2 (\1)', linha)
                plano = html.unescape(re.sub(r'</?(?:b|i|code)>', '', linha))
                for char in plano:
                    token = html.escape(char, quote=False)
                    if len(atual) + len(token) > cls.LIMITE:
                        partes.append(atual)
                        atual = ""
                    atual += token
            else:
                atual = f"{atual}\n{linha}" if atual else linha
        return partes + [atual]

    def send(self, text: str) -> bool:
        if len(text) > self.LIMITE:
            return all(self.send(parte) for parte in self.partes(text))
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
        if resp.status_code != 200:
            log.error("Falha no Telegram (HTTP %s)", resp.status_code)
            return False
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("ok") is not True:
            log.warning("Telegram não confirmou a entrega")
            return False
        return True
