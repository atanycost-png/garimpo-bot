from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def brl(v: float) -> str:
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


class Telegram:
    def __init__(self, session, token: str | None, chat_id: str | None):
        self.session, self.token, self.chat_id = session, token, chat_id

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, text: str) -> bool:
        if not self.enabled:
            log.warning("Telegram desativado (falta TELEGRAM_TOKEN/TELEGRAM_CHAT_ID no .env). Mensagem:\n%s", text)
            return False
        resp = self.session.post(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            json={
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=20,
        )
        if not resp.ok:
            log.error("Falha no Telegram (%s): %s", resp.status_code, resp.text[:300])
            return False
        return True
