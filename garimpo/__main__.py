"""Garimpo — monitor de preços pessoal.

Uso:
  python -m garimpo run            # roda para sempre (intervalo do config)
  python -m garimpo once           # uma rodada só (bom para testar)
  python -m garimpo stats [dias]   # mín / p25 / mediana dos menores preços diários
  python -m garimpo resumo         # manda o resumo do dia no Telegram agora
  python -m garimpo test-telegram  # manda uma mensagem de teste
  python -m garimpo testar <loja> "<termo>"  # mostra tudo que a loja devolve (sem filtros)
"""
from __future__ import annotations

import html
import logging
import os
import random
import sys
import time

import requests
import yaml

from .db import DB
from .models import Limits, Offer, Product, level
from .stores import STORES
from .telegram import Telegram, brl

log = logging.getLogger("garimpo")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}

INTERVALO_MINIMO_SEG = 60     # trava de segurança: nunca menos de 1 min entre rodadas
FALHAS_PARA_AVISAR = 5        # rodadas seguidas com erro numa loja antes de avisar
QUEDA_MINIMA_REALERTA = 0.01  # só alerta de novo o mesmo item se cair mais 1%
PAUSA_BLOQUEIO_MIN = 5        # 1º bloqueio (403/429): pausa a loja 5 min, depois 10, 20... até 60


AGREGADORES = {"gpubipolar"}


def _norm(nome: str) -> str:
    return " ".join(nome.lower().split())


def load_config(path: str) -> tuple[dict, list[Product]]:
    if not os.path.isfile(path):
        sys.exit(
            f"Config não encontrado em {path}.\n"
            "Crie o seu a partir do exemplo:  cp config.example.yaml config.yaml\n"
            "(se aparecer uma PASTA config.yaml, apague com `rmdir config.yaml` e copie de novo)"
        )
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    produtos = [Product(key=k, **v) for k, v in (cfg.get("produtos") or {}).items()]
    return cfg.get("geral") or {}, produtos


def is_block(err: Exception) -> bool:
    resp = getattr(err, "response", None)
    if resp is not None and resp.status_code in (403, 429, 503):
        return True
    return isinstance(err, ValueError) and "bloqueada" in str(err)


class Garimpo:
    def __init__(self, config_path: str, db_path: str):
        self.geral, self.produtos = load_config(config_path)
        self.db = DB(db_path)
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.tg = Telegram(
            self.session,
            os.environ.get("TELEGRAM_TOKEN"),
            os.environ.get("TELEGRAM_CHAT_ID"),
        )
        self.falhas: dict[str, int] = {}
        self.bloqueios: dict[str, int] = {}
        self.pausada_ate: dict[str, float] = {}

    # ---------- limites (manuais ou automáticos) ----------
    def limits(self, p: Product) -> Limits:
        if not p.auto:
            return p.manual_limits
        dias = int(self.geral.get("auto_dias", 30))
        minimo = int(self.geral.get("auto_min_dias", 14))
        s = self.db.stats(p.key, dias)
        if not s or s["dias_com_dados"] < minimo:
            return p.manual_limits
        c, a = s["parcelado"], s["avista"]
        return Limits(
            alvo_parcelado=round(c["p25"], 2),
            teto_parcelado=round(c["mediana"], 2),
            alvo_avista=round(a["p25"], 2),
            teto_avista=round(a["mediana"], 2),
            origem=f"auto ({s['dias_com_dados']} dias)",
        )

    # ---------- coleta ----------
    def coletar(self, produto: Product) -> list[Offer]:
        tarefas = []  # (loja, função sem argumentos)
        paginas = self.geral.get("paginas", 2)
        for loja, termos in produto.buscas.items():
            mod = STORES.get(loja)
            for termo in termos:
                if mod:
                    tarefas.append((loja, lambda m=mod, t=termo: m.fetch(self.session, t, max_pages=paginas)))
        for loja, codigos in produto.codigos.items():
            mod = STORES.get(loja)
            for codigo in codigos:
                if mod and hasattr(mod, "fetch_product"):
                    tarefas.append((loja, lambda m=mod, c=codigo: m.fetch_product(self.session, c)))
        for loja in set(produto.buscas) | set(produto.codigos):
            if loja not in STORES:
                log.warning("Loja '%s' ainda não implementada, ignorando", loja)

        # fontes agregadoras (ex.: planilha do GPU Bipolar) por último: se a mesma
        # loja já foi lida direto, a cópia agregada do mesmo produto é ignorada
        tarefas.sort(key=lambda t: t[0] in AGREGADORES)
        vistos: dict[tuple[str, str], Offer] = {}
        nomes: set[tuple[str, str]] = set()
        for loja, tarefa in tarefas:
            if time.time() < self.pausada_ate.get(loja, 0):
                continue
            try:
                ofertas = tarefa()
                self._ok(loja)
            except Exception as e:  # noqa: BLE001
                self._falhou(loja, e)
                continue
            for o in ofertas:
                if not produto.matches(o):
                    continue
                chave_nome = (o.store, _norm(o.name))
                if loja in AGREGADORES and chave_nome in nomes:
                    continue
                vistos[(o.store, o.code)] = o
                nomes.add(chave_nome)
            time.sleep(random.uniform(1, 3))
        return list(vistos.values())

    def _ok(self, loja: str) -> None:
        if self.falhas.get(loja, 0) >= FALHAS_PARA_AVISAR:
            self.tg.send(f"✅ <b>{loja}</b> voltou a responder.")
        self.falhas[loja] = 0
        self.bloqueios[loja] = 0

    def _falhou(self, loja: str, erro: Exception) -> None:
        n = self.falhas.get(loja, 0) + 1
        self.falhas[loja] = n
        if is_block(erro):
            b = self.bloqueios.get(loja, 0) + 1
            self.bloqueios[loja] = b
            pausa = min(60, PAUSA_BLOQUEIO_MIN * 2 ** (b - 1))
            self.pausada_ate[loja] = time.time() + pausa * 60
            log.warning("Loja %s bloqueou (%s). Pausando %d min.", loja, erro, pausa)
        else:
            log.error("Erro na loja %s (%d seguidas): %s", loja, n, erro)
        if n == FALHAS_PARA_AVISAR:
            self.tg.send(
                f"⚠️ <b>{loja}</b> falhou {n} vezes seguidas.\n"
                f"Último erro: <code>{html.escape(str(erro))[:300]}</code>"
            )

    # ---------- rodada ----------
    def rodada(self) -> None:
        for p in self.produtos:
            ofertas = self.coletar(p)
            if not ofertas:
                log.info("[%s] nenhuma oferta encontrada", p.key)
                continue

            lim = self.limits(p)  # calculado ANTES de salvar a rodada atual
            menor_antes = self.db.min_ever(p.key)
            self.db.save(p.key, ofertas)
            melhor = min(ofertas, key=lambda o: o.price_parcelado)
            log.info(
                "[%s] %d ofertas | melhor: %s parcelado / %s à vista (%s - %s) | limites %s",
                p.key, len(ofertas), brl(melhor.price_parcelado),
                brl(melhor.price_avista), melhor.store, melhor.seller, lim.origem,
            )

            for o in sorted(ofertas, key=lambda o: o.price_parcelado):
                nivel = level(o, lim)
                if not nivel:
                    continue
                if nivel == "teto" and not self.geral.get("alertar_teto", True):
                    continue
                anterior = self.db.last_alert(p.key, o, nivel)
                if anterior is not None and o.price_parcelado > anterior * (1 - QUEDA_MINIMA_REALERTA):
                    continue
                recorde = menor_antes is not None and o.price_parcelado < menor_antes
                self.tg.send(self._mensagem(p, o, nivel, recorde, lim))
                self.db.mark_alert(p.key, o, nivel, o.price_parcelado)

        self.talvez_resumo()

    def _mensagem(self, p: Product, o: Offer, nivel: str, recorde: bool, lim: Limits) -> str:
        titulo = "🔥 <b>PREÇO ALVO</b>" if nivel == "alvo" else "✅ <b>Abaixo do teto</b>"
        vendedor = html.escape(o.seller)
        if not o.official:
            vendedor += " ⚠️ <i>vendedor parceiro: confira reputação e garantia</i>"
        linhas = [
            f"{titulo} — {html.escape(p.nome)}",
            f"<a href=\"{html.escape(o.url)}\">{html.escape(o.name[:120])}</a>",
            f"💳 {brl(o.price_parcelado)} parcelado  |  💸 {brl(o.price_avista)} à vista",
            f"🏪 {html.escape(o.store)} — {vendedor}",
        ]
        if o.promo:
            linhas.append(f"⚡ Oferta: {html.escape(o.promo)}")
        if o.openbox:
            linhas.append("📦 <b>Open box</b> (produto aberto/vitrine)")
        if recorde:
            linhas.append("📉 Menor preço já registrado pelo Garimpo!")
        linhas.append(self._linha_limites(lim))
        linhas.append(o.url)
        return "\n".join(linhas)

    @staticmethod
    def _linha_limites(lim: Limits) -> str:
        partes = []
        if lim.alvo_parcelado:
            partes.append(f"alvo {brl(lim.alvo_parcelado)}")
        if lim.teto_parcelado:
            partes.append(f"teto {brl(lim.teto_parcelado)}")
        return "🎯 " + (" / ".join(partes) or "sem limites") + f" (parcelado, {lim.origem})"

    # ---------- resumo diário ----------
    def talvez_resumo(self) -> None:
        hora = self.geral.get("resumo_diario")  # ex.: "21:00"
        if not hora:
            return
        hoje = time.strftime("%Y-%m-%d")
        if time.strftime("%H:%M") < str(hora) or self.db.get_meta("ultimo_resumo") == hoje:
            return
        self.enviar_resumo()
        self.db.set_meta("ultimo_resumo", hoje)

    def enviar_resumo(self) -> None:
        hoje = time.strftime("%Y-%m-%d")
        dias = int(self.geral.get("auto_dias", 30))
        linhas = [f"📊 <b>Resumo do Garimpo</b> — {time.strftime('%d/%m')}"]
        for p in self.produtos:
            linhas.append(f"\n<b>{html.escape(p.nome)}</b>")
            best = self.db.best_on(p.key, hoje)
            if best:
                linhas.append(
                    f"Menor hoje: {brl(best['preco_parcelado'])} parcelado / "
                    f"{brl(best['preco_avista'])} à vista ({best['loja']} - {html.escape(best['vendedor'] or '')})"
                )
            else:
                linhas.append("Sem ofertas em estoque hoje.")
            s = self.db.stats(p.key, dias)
            if s:
                c = s["parcelado"]
                linhas.append(
                    f"{s['dias_com_dados']} dias: mín {brl(c['min'])} | p25 {brl(c['p25'])} | "
                    f"mediana {brl(c['mediana'])}"
                )
            linhas.append(self._linha_limites(self.limits(p)))
        self.tg.send("\n".join(linhas))

    # ---------- loop ----------
    def loop(self) -> None:
        intervalo = max(INTERVALO_MINIMO_SEG, float(self.geral.get("intervalo_minutos", 3)) * 60)
        log.info("Garimpo iniciado: %d produtos, a cada %.0f s", len(self.produtos), intervalo)
        while True:
            inicio = time.time()
            try:
                self.rodada()
            except Exception:  # noqa: BLE001
                log.exception("Erro inesperado na rodada")
            espera = intervalo * random.uniform(0.85, 1.15) - (time.time() - inicio)
            time.sleep(max(15, espera))

    def print_stats(self, dias: int) -> None:
        for p in self.produtos:
            s = self.db.stats(p.key, dias)
            lim = self.limits(p)
            if not s:
                print(f"{p.nome}: sem dados ainda")
                continue
            a, c = s["avista"], s["parcelado"]
            print(f"\n{p.nome} — últimos {dias} dias ({s['dias_com_dados']} dias com dados)")
            print(f"  À vista:   mín {brl(a['min'])} | p25 {brl(a['p25'])} | mediana {brl(a['mediana'])}")
            print(f"  Parcelado: mín {brl(c['min'])} | p25 {brl(c['p25'])} | mediana {brl(c['mediana'])}")
            print(f"  Em uso: alvo {lim.alvo_parcelado} / teto {lim.teto_parcelado} ({lim.origem})")


def main(argv: list[str]) -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    cmd = argv[1] if len(argv) > 1 else "run"
    g = Garimpo(
        os.environ.get("CONFIG", "config.yaml"),
        os.environ.get("DB_PATH", "data/garimpo.db"),
    )
    if cmd == "run":
        g.loop()
    elif cmd == "once":
        g.rodada()
    elif cmd == "stats":
        g.print_stats(int(argv[2]) if len(argv) > 2 else 30)
    elif cmd == "resumo":
        g.enviar_resumo()
    elif cmd == "testar":
        if len(argv) < 4 or argv[2] not in STORES:
            print(f"Uso: python -m garimpo testar <{'|'.join(STORES)}> \"termo\"")
            sys.exit(1)
        ofertas = STORES[argv[2]].fetch(g.session, argv[3], max_pages=1)
        for o in sorted(ofertas, key=lambda o: o.price_parcelado):
            flags = ("" if o.available else " [esgotado]") + (" [open box]" if o.openbox else "")
            print(f"{brl(o.price_parcelado):>14} | {brl(o.price_avista):>14} | {o.seller[:18]:18} | {o.name[:80]}{flags}")
        print(f"\n{len(ofertas)} ofertas (parcelado | à vista | vendedor | nome)")
    elif cmd == "test-telegram":
        ok = g.tg.send("⛏️ Garimpo conectado!")
        print("✅ Mensagem enviada ao Telegram." if ok else "❌ Não foi possível enviar. Veja o erro acima.")
        sys.exit(0 if ok else 1)
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv)
