"""Garimpo — monitor de preços pessoal.

Uso:
  python -m garimpo run            # roda para sempre (intervalo do config)
  python -m garimpo once           # uma rodada só (bom para testar)
  python -m garimpo saude          # últimas coletas por loja e produto
  python -m garimpo stats [dias]   # mín / p25 / mediana dos menores preços diários
  python -m garimpo resumo         # manda o resumo do dia no Telegram agora
  python -m garimpo test-telegram  # manda uma mensagem de teste
  python -m garimpo radar <loja> "<termo>"  # salva mudanças no radar local
  python -m garimpo radar listar|historico  # consulta local sem rede
  python -m garimpo descobrir <loja> "<termo>"  # consulta manual em agregadores
  python -m garimpo testar <loja> "<termo>"  # mostra tudo que a loja devolve (sem filtros)
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import html
import json
import logging
import os
import random
import re
import sys
import time
import threading
import tempfile

import requests
import yaml

from .db import DB
from .models import Limits, Offer, Product, faixas, level
from .stores import STORES, get_store
from .stores.catalogo import ErroCatalogo, FalhaPagina
from .telegram import Telegram, brl, quantidade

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


def load_config(path: str) -> tuple[dict, list[Product]]:
    if not os.path.isfile(path):
        sys.exit(
            f"Config não encontrado em {path}.\n"
            "Crie o seu a partir do exemplo:  cp config.example.yaml config.yaml\n"
            "(se aparecer uma PASTA config.yaml, apague com `rmdir config.yaml` e copie de novo)"
        )
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    from .regras_radar import derivar
    herdadas = []
    produtos = []
    for chave, campos in (cfg.get("produtos") or {}).items():
        try:
            dados = dict(campos or {})
            radar = dados.pop("radar", {})
            if any(k in dados for k in ("gpu", "cpu", "ram")):
                dados.setdefault("incluir", [])
            p = Product(key=chave, **dados)
            regra = derivar(p, radar, (cfg.get("geral") or {}).get("alertar_teto", True))
            if regra:
                herdadas.append(regra)
            for padrao in p.incluir + p.excluir:
                re.compile(padrao)
        except TypeError as e:
            sys.exit(f"config.yaml: produto '{chave}' tem um campo desconhecido ou faltando ({e})")
        except re.error as e:
            sys.exit(f"config.yaml: produto '{chave}' tem uma expressão regular inválida: {padrao!r} ({e})")
        except ValueError as e:
            sys.exit(f"config.yaml: {e}")
        produtos.append(p)
    geral = cfg.get("geral") or {}
    limite = geral.get("lojas_simultaneas", 1)
    if type(limite) is not int or not 1 <= limite <= 3:
        sys.exit("geral.lojas_simultaneas: use 1, 2 ou 3")
    if type(geral.get("amazon_detalhes", False)) is not bool:
        sys.exit("geral.amazon_detalhes: use true ou false")
    if "radar" in cfg:
        geral["radar"] = cfg["radar"]
    if herdadas:
        radar = geral.setdefault("radar", {})
        if not isinstance(radar, dict) or not isinstance(radar.get("buscas", []), list):
            sys.exit("config.yaml: confira radar.buscas")
        radar.setdefault("buscas", []).extend(herdadas)
    return geral, produtos


def hora_config(valor) -> str | None:
    """Normaliza o horário do config para "HH:MM".

    O YAML lê `21:00` sem aspas como o número 1260 (base 60), e "9:00" sem o zero
    quebraria a comparação de texto; aqui os dois viram "21:00" / "09:00".
    """
    if valor is None or valor == "":
        return None
    if isinstance(valor, int):
        return f"{valor // 60:02d}:{valor % 60:02d}"
    h, _, m = str(valor).strip().partition(":")
    return f"{int(h):02d}:{int(m or 0):02d}"


def is_block(err: Exception) -> bool:
    resp = getattr(err, "response", None)
    if resp is not None and resp.status_code in (403, 429, 503):
        return True
    return isinstance(err, ValueError) and "bloqueada" in str(err)


class Garimpo:
    def __init__(self, config_path: str, db_path: str):
        self.geral, self.produtos = load_config(config_path)
        from .radar_auto import Radar
        self.radar = Radar(self.geral.get("radar", {}), db_path, HEADERS)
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
        self.lojas_ok: set[str] = set()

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
        auto_cartao = c is not None and s["dias_parcelado"] >= minimo
        origem = f"auto ({quantidade(s['dias_com_dados'], 'dia')} à vista, {s['dias_parcelado']} no cartão)"
        if not auto_cartao:
            origem = f"auto à vista ({quantidade(s['dias_com_dados'], 'dia')}), cartão manual"
        return Limits(
            alvo_parcelado=round(c["p25"], 2) if auto_cartao else p.alvo_parcelado,
            teto_parcelado=round(c["mediana"], 2) if auto_cartao else p.teto_parcelado,
            alvo_avista=round(a["p25"], 2),
            teto_avista=round(a["mediana"], 2),
            origem=origem,
        )

    # ---------- coleta ----------
    def _consultas(self, tarefas):
        """No máximo uma tarefa em voo por loja. Consumir na ordem original."""
        limite = self.geral.get('lojas_simultaneas', 1)

        def executar(tarefa, sessao):
            try:
                ofertas = tarefa(sessao)
            except Exception as exc:
                if isinstance(exc, FalhaPagina) and exc.ofertas:
                    time.sleep(random.uniform(1, 3))
                return None, exc
            time.sleep(random.uniform(1, 3))
            return ofertas, None

        if limite == 1:
            for loja, tarefa in tarefas:
                if time.time() >= self.pausada_ate.get(loja, 0):
                    yield loja, *executar(tarefa, self.session)
            return

        with ExitStack() as stack:
            # A Amazon mantém a sessão da consulta de detalhes, após as buscas.
            sessoes = {'amazon': self.session}
            filas = {}
            for loja, tarefa in tarefas:
                if loja not in sessoes:
                    sessao = stack.enter_context(requests.Session())
                    sessao.headers.update(self.session.headers)
                    sessoes[loja] = sessao
                filas.setdefault(loja, []).append(tarefa)
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=limite))
            pendentes = {}

            def agendar(loja):
                if filas[loja] and time.time() >= self.pausada_ate.get(loja, 0):
                    pendentes[loja] = pool.submit(executar, filas[loja].pop(0), sessoes[loja])

            for loja in filas:
                agendar(loja)
            for loja, _ in tarefas:
                if loja in pendentes:
                    yield loja, *pendentes.pop(loja).result()
                    # O consumidor já aplicou eventual bloqueio na thread principal.
                    agendar(loja)

    def coletar(self, produto: Product) -> list[Offer]:
        tarefas = []  # (loja, função que recebe a sessão)
        paginas = self.geral.get("paginas", 2)
        for loja, termos in produto.buscas.items():
            mod = get_store(loja)
            for termo in termos:
                if mod:
                    tarefas.append((loja, lambda s, m=mod, t=termo: m.fetch(s, t, max_pages=paginas)))
        for loja, codigos in produto.codigos.items():
            mod = get_store(loja)
            for codigo in codigos:
                if mod and hasattr(mod, "fetch_product"):
                    tarefas.append((loja, lambda s, m=mod, c=codigo: m.fetch_product(s, c)))
        for loja in set(produto.buscas) | set(produto.codigos):
            if get_store(loja) is None:
                log.warning("Loja '%s' ainda não implementada, ignorando", loja)

        vistos: dict[tuple[str, str], Offer] = {}
        erros: dict[str, Exception] = {}
        com_resultado: set[str] = set()
        self.lojas_ok: set[str] = set()  # lojas que responderam em TODAS as consultas deste produto
        for loja, ofertas, e in self._consultas(tarefas):
            if e is not None:
                self._falhou(loja, e)
                erros[loja] = e
                if not isinstance(e, FalhaPagina) or not e.ofertas:
                    continue
                ofertas = e.ofertas
            self.lojas_ok.add(loja)
            if ofertas:
                com_resultado.add(loja)
            for o in ofertas:
                if produto.matches(o):
                    vistos[(o.store, o.code)] = o
        for loja in self.lojas_ok | erros.keys():
            erro = erros.get(loja)
            motivo = None
            if erro is not None:
                codigo = getattr(getattr(erro, "response", None), "status_code", None)
                motivo = f"HTTP {codigo}" if codigo else type(erro).__name__
                if isinstance(erro, ErroCatalogo):
                    motivo = str(erro)
                estado = "bloqueado" if is_block(erro) else "erro"
                if loja in self.lojas_ok:
                    estado = "parcial"
            else:
                self._ok(loja)
                estado = "ok" if loja in com_resultado else "vazio"
            self.db.registrar_saude(produto.key, loja, estado, motivo)
        self.lojas_ok.difference_update(erros)
        self._detalhar_amazon(produto, vistos)
        return list(vistos.values())

    def _detalhar_amazon(self, p: Product, vistos: dict[tuple[str, str], Offer]) -> None:
        """Reserva por produto. Nunca reutiliza preço ou vendedor de outra rodada."""
        if not self.geral.get("amazon_detalhes") or "amazon" not in self.lojas_ok:
            return
        if not p.buscas.get("amazon") or p.codigos.get("amazon"):
            return  # URLs individuais já têm sua própria consulta.
        alvo = min((o for o in vistos.values() if o.store == "amazon"),
                   key=lambda o: (o.price_avista, o.code), default=None)
        if alvo is None:
            return
        chave = "amazon_detalhes:" + p.key
        agora = time.time()
        if agora < float(self.db.get_meta(chave) or 0):
            return
        self.db.set_meta(chave, str(agora + 900))
        historico = 'amazon_inconclusivo:' + p.key
        anterior, n = json.loads(self.db.get_meta(historico) or '[null, 0]')
        if anterior != alvo.code:
            n = 0
        if n >= 2:
            alternativa = min((o for o in vistos.values() if o.store == 'amazon' and o.code != alvo.code),
                              key=lambda o: (o.price_avista, o.code), default=None)
            if alternativa:
                alvo, n = alternativa, 0
        self.db.set_meta(historico, '[null, 0]')
        try:
            detalhes = get_store("amazon").fetch_product(self.session, alvo.code)
        except (ErroCatalogo, requests.RequestException) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(exc, ErroCatalogo) and not is_block(exc):
                self.db.set_meta(historico, json.dumps([alvo.code, n + 1]))
            if is_block(exc):
                self._falhou("amazon", ErroCatalogo("página bloqueada no detalhe Amazon"))
            log.info("[%s] Amazon %s: detalhe não confirmado (%s); mantendo apenas a busca",
                     p.key, alvo.code, str(exc) if isinstance(exc, ErroCatalogo) else status or type(exc).__name__)
            return
        chave_item = (alvo.store, alvo.code)
        if not detalhes:
            vistos.pop(chave_item)
            return
        item = detalhes[0]
        if (item.store, item.code) != chave_item:
            return
        if not p.matches(item):
            vistos.pop(chave_item)
            return
        vistos[chave_item] = item
        log.info("[%s] Amazon %s: detalhe atualizado; cartão confirmado: %s",
                 p.key, alvo.code, not item.so_pix)

    def _ok(self, loja: str) -> None:
        if self.falhas.get(loja, 0) >= FALHAS_PARA_AVISAR:
            self.tg.send(f"✅ <b>{loja}</b> voltou a responder.")
        self.falhas[loja] = 0
        self.bloqueios[loja] = 0

    def _falhou(self, loja: str, erro: Exception) -> None:
        n = self.falhas.get(loja, 0) + 1
        self.falhas[loja] = n
        bloqueada = is_block(erro)
        if bloqueada or (loja == "amazon" and isinstance(erro, FalhaPagina) and n >= 3):
            b = self.bloqueios.get(loja, 0) + 1
            self.bloqueios[loja] = b
            pausa = min(60, PAUSA_BLOQUEIO_MIN * 2 ** min(b - 1, 4))
            self.pausada_ate[loja] = time.time() + pausa * 60
            motivo = "bloqueou" if bloqueada else "com falhas repetidas"
            log.warning("Loja %s %s (%s). Pausando %d min.", loja, motivo, erro, pausa)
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
            faltantes = (set(p.buscas) | set(p.codigos)) - self.lojas_ok
            if faltantes:
                log.info('[%s] cobertura incompleta: %s', p.key, ', '.join(sorted(faltantes)))
            self._rearmar_sumidos(p, ofertas)
            if not ofertas:
                log.info("[%s] nenhuma oferta encontrada", p.key)
                continue

            lim = self.limits(p)  # calculado ANTES de salvar a rodada atual
            menor_antes = self.db.min_ever(p.key)
            self.db.migrar_alertas(p.key)
            self.db.save(p.key, ofertas)
            vista = min(ofertas, key=lambda o: o.price_avista)
            cartao = min((o for o in ofertas if not o.so_pix), key=lambda o: o.price_parcelado, default=None)
            melhores = f"{brl(vista.price_avista)} à vista ({vista.store} - {vista.seller})"
            if cartao:
                melhores += f" / {brl(cartao.price_parcelado)} parcelado ({cartao.store} - {cartao.seller})"
            log.info("[%s] %s | %s | limites %s", p.key, quantidade(len(ofertas), "oferta"), melhores, lim.origem)

            for o in sorted(ofertas, key=lambda o: o.preco_ref):
                nivel = level(o, lim)
                if not nivel:
                    # subiu acima do teto: se voltar a cair, avisa de novo
                    if o.store == "amazon" and o.so_pix and self.geral.get("amazon_detalhes"):
                        self.db.clear_alerts_avista(p.key, o.store, o.code)
                    else:
                        self.db.clear_alerts(p.key, o.store, o.code)
                    continue
                if nivel == "teto" and not self.geral.get("alertar_teto", True):
                    continue
                referencias = faixas(o, lim)
                if not self.geral.get("alertar_teto", True):
                    referencias = {k: v for k, v in referencias.items() if k.startswith("alvo:")}
                for chave, valor in referencias.items():
                    anterior = self.db.last_alert(p.key, o, chave)
                    if anterior is None or valor <= anterior * (1 - QUEDA_MINIMA_REALERTA):
                        break
                else:
                    continue
                recorde = not o.so_pix and menor_antes is not None and o.price_parcelado < menor_antes
                if self.tg.send(self._mensagem(p, o, nivel, recorde, lim)) is not True:
                    continue
                # Ao subir do alvo ao teto da mesma modalidade, não repetir.
                referencias.update({k.replace("alvo:", "teto:"): v for k, v in referencias.items()
                                    if k.startswith("alvo:")})
                self.db.confirmar_alertas(p.key, o, referencias)

        self.talvez_resumo()

    def _rearmar_sumidos(self, p: Product, ofertas: list[Offer]) -> None:
        """Conte só ausências em coletas completas; qualquer presença zera a série."""
        chave = 'ausencias:' + p.key
        anterior = self.db.get_meta(chave)
        contagens = json.loads(anterior or '{}')
        presentes = {(o.store, o.code) for o in ofertas}
        novas = {}
        for loja, codigo in self.db.alerted_items(p.key) - presentes:
            item = json.dumps([loja, codigo])
            n = contagens.get(item, 0) + int(loja in self.lojas_ok)
            if n >= 3:
                self.db.clear_alerts(p.key, loja, codigo)
            elif n:
                novas[item] = n
        if novas != contagens:
            self.db.set_meta(chave, json.dumps(novas))

    def _mensagem(self, p: Product, o: Offer, nivel: str, recorde: bool, lim: Limits) -> str:
        titulo = "🔥 <b>PREÇO ALVO</b>" if nivel == "alvo" else "✅ <b>Abaixo do teto</b>"
        vendedor = html.escape(o.seller)
        if not o.official:
            vendedor += " ⚠️ <i>vendedor parceiro: confira reputação e garantia</i>"
        linhas = [
            f"{titulo} — {html.escape(p.nome)}",
            f"<a href=\"{html.escape(o.url)}\">{html.escape(o.name[:120])}</a>",
            (f"💸 {brl(o.price_avista)} à vista (parcelamento não confirmado)" if o.so_pix
             else f"💳 {brl(o.price_parcelado)} parcelado  |  💸 {brl(o.price_avista)} à vista"),
            f"🏪 {html.escape(o.store)} — {vendedor}",
        ]
        if o.envio_estimado:
            linhas.append(f"🟡 Envio estimado {html.escape(o.envio_estimado)} (não é pronta entrega confirmada)")
        if o.importacao:
            linhas.append("🌎 A página indica tributos de importação incluídos.")
        if o.promo:
            linhas.append(f"⚡ Oferta: {html.escape(o.promo)}")
        if o.openbox:
            linhas.append("📦 <b>Open box</b> (produto aberto/vitrine)")
        if recorde:
            linhas.append("📉 Menor preço já registrado pelo Garimpo!")
        linhas.append(self._linha_limites(lim))
        linhas.append(html.escape(o.url))
        return "\n".join(linhas)

    @staticmethod
    def _linha_limites(lim: Limits) -> str:
        def par(alvo, teto, rotulo):
            partes = []
            if alvo:
                partes.append(f"alvo {brl(alvo)}")
            if teto:
                partes.append(f"teto {brl(teto)}")
            return f"{' / '.join(partes)} ({rotulo})" if partes else None

        linhas = [x for x in (par(lim.alvo_parcelado, lim.teto_parcelado, "cartão"),
                              par(lim.alvo_avista, lim.teto_avista, "à vista")) if x]
        return "🎯 " + (" · ".join(linhas) or "sem limites") + f" — {lim.origem}"

    # ---------- resumo diário ----------
    def talvez_resumo(self) -> None:
        hora = hora_config(self.geral.get("resumo_diario"))  # ex.: "21:00"
        if not hora:
            return
        hoje = time.strftime("%Y-%m-%d")
        if time.strftime("%H:%M") < hora or self.db.get_meta("ultimo_resumo") == hoje:
            return
        if self.db.get_meta("ultima_limpeza_direta") != hoje:
            self.limpar_historico()
            self.db.set_meta("ultima_limpeza_direta", hoje)
        # Congelar o texto para que uma nova coleta não mude os blocos pendentes.
        chave = "resumo_pendente"
        estado: dict = json.loads(self.db.get_meta(chave) or "{}")
        destino = [hoje, self.tg.chat_id, os.getenv("TELEGRAM_RADAR_CHAT_ID"),
                   self.radar.ativo, self.radar.cfg.get("incluir_no_resumo")]
        if estado.get("destino") != destino:
            estado = {"destino": destino, "partes": Telegram.partes(self.montar_resumo())}
        while estado["partes"]:
            if self.tg.send(estado["partes"][0]) is not True:
                return
            estado["partes"].pop(0)
            self.db.set_meta(chave, json.dumps(estado))
        self.db.set_meta("ultimo_resumo", hoje)
        self.db.set_meta(chave, "{}")

    def limpar_historico(self):
        dias = int(self.geral.get("historico_dias", 365))
        apagadas = self.db.prune(dias)
        if apagadas:
            log.info("Histórico: %s com mais de %s", quantidade(apagadas, "observação removida", "observações removidas"), quantidade(dias, "dia"))

    def montar_resumo(self) -> str:
        hoje = time.strftime("%Y-%m-%d")
        dias = int(self.geral.get("auto_dias", 30))
        linhas = [f"📊 <b>Resumo do Garimpo</b> — {time.strftime('%d/%m')}"]
        separado = os.getenv("TELEGRAM_RADAR_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID")
        integrar = self.radar.ativo and self.radar.cfg.get("incluir_no_resumo", separado == os.getenv("TELEGRAM_CHAT_ID"))
        if integrar:
            linhas.append("🏪 <b>Monitor direto</b>")
        for p in self.produtos:
            linhas.append(f"\n<b>{html.escape(p.nome)}</b>")
            precos = []
            for cartao, label in ((False, "à vista"), (True, "parcelado")):
                best = self.db.best_on(p.key, hoje, cartao=cartao)
                if best:
                    origem = html.escape(f"{best['loja']} - {best['vendedor']}")
                    precos.append(f"{brl(best['valor'])} {label} ({origem})")
            linhas.append("Menor hoje: " + " / ".join(precos) if precos else "Sem ofertas registradas hoje.")
            s = self.db.stats(p.key, dias)
            if s:
                for label, values, count in (("À vista", s["avista"], s["dias_com_dados"]),
                                             ("Cartão", s["parcelado"], s["dias_parcelado"])):
                    if values:
                        linhas.append(f"{label} ({quantidade(count, 'dia')}): mín {brl(values['min'])} | "
                                      f"p25 {brl(values['p25'])} | mediana {brl(values['mediana'])}")
            linhas.append(self._linha_limites(self.limits(p)))
        if integrar:
            from .painel import resumo
            linhas.extend(resumo(self.db.conn))
        return "\n".join(linhas)

    def enviar_resumo(self) -> bool:
        return self.tg.send(self.montar_resumo()) is not False

    # ---------- loop ----------
    def loop(self) -> None:
        if self.radar.ativo:
            threading.Thread(target=self.radar.loop, name="radar", daemon=True).start()
        intervalo = max(INTERVALO_MINIMO_SEG, float(self.geral.get("intervalo_minutos", 3)) * 60)
        log.info("Garimpo iniciado: %s, a cada %.0f s", quantidade(len(self.produtos), "produto"), intervalo)
        while True:
            inicio = time.time()
            try:
                self.rodada()
            except Exception:  # noqa: BLE001
                log.exception("Erro inesperado na rodada")
            espera = intervalo * random.uniform(0.85, 1.15) - (time.time() - inicio)
            time.sleep(max(15, espera))

    def print_saude(self) -> None:
        def data(ts):
            return time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(ts)) if ts is not None else "nunca"

        from .radar_auto import saude_radar
        linhas = saude_radar(self.db.conn, radar=self.radar)
        ativas = {(p.key, loja) for p in self.produtos for loja in set(p.buscas) | set(p.codigos)}
        for row in self.db.saude():
            motivo = f" ({row['motivo']})" if row["motivo"] else ""
            texto = (f"Direto | {row['loja']} / {row['produto']}: {row['estado']}{motivo} | "
                     f"tentativa: {data(row['tentativa'])} | sucesso: {data(row['sucesso'])} | "
                     f"falhas: {row['falhas']} ({row['consecutivas']} seguidas)")
            if (row["produto"], row["loja"]) in ativas:
                linhas.append((row["consecutivas"], texto))
            else:
                linhas.append((0, "Inativa | " + texto))
        if not linhas:
            print("Sem coletas registradas. Execute once ou run.")
            return
        recorrentes = sum(n >= 2 for n, _ in linhas)
        print(quantidade(recorrentes, "falha recorrente", "falhas recorrentes") + " (2 ou mais seguidas)")
        for n, texto in sorted(linhas, key=lambda x: -x[0]):
            print(("⚠ " if n >= 2 else "") + texto)

    def print_stats(self, dias: int) -> None:
        for p in self.produtos:
            s = self.db.stats(p.key, dias)
            lim = self.limits(p)
            if not s:
                print(f"{p.nome}: sem dados ainda")
                continue
            a, c = s["avista"], s["parcelado"]
            print(f"\n{p.nome} — {'último' if dias == 1 else 'últimos'} {quantidade(dias, 'dia')} ({quantidade(s['dias_com_dados'], 'dia')} com dados)")
            print(f"  À vista:   mín {brl(a['min'])} | p25 {brl(a['p25'])} | mediana {brl(a['mediana'])}")
            if c:
                print(f"  Parcelado ({quantidade(s['dias_parcelado'], 'dia')}): mín {brl(c['min'])} | "
                      f"p25 {brl(c['p25'])} | mediana {brl(c['mediana'])}")
            else:
                print("  Parcelado: sem dados")
            print("  Em uso:", self._linha_limites(lim))


def main(argv: list[str]) -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd == "cobertura":
        from .descoberta import cobertura
        cobertura(argv[2:], HEADERS)
        return
    if argv[1:] == ["radar", "saude"]:
        from .radar_auto import mostrar_saude
        mostrar_saude(os.environ.get("DB_PATH", "data/garimpo.db"))
        return
    if argv[1:] == ["radar", "simular"]:
        from .radar_auto import Radar
        geral, _ = load_config(os.environ.get("CONFIG", "config.yaml"))
        cfg = geral.get("radar")
        if not isinstance(cfg, dict):
            raise SystemExit("Configure radar.buscas para simular")
        with tempfile.TemporaryDirectory() as tmp:
            radar = Radar(dict(cfg, ativo=True, avisar_primeira_rodada=True),
                          os.path.join(tmp, "simulacao.db"), HEADERS)
            radar.rodada(simular=True)
        return
    if cmd in ("descobrir", "radar"):
        from .descoberta import executar
        path = os.environ.get("DB_PATH", "data/garimpo.db") if cmd == "radar" else None
        if path is not None and len(argv) == 3 and argv[2] in ("listar", "historico"):
            from .radar import mostrar
            mostrar(path, historico=argv[2] == "historico")
        else:
            executar(argv[2:], HEADERS, path)
        return
    g = Garimpo(
        os.environ.get("CONFIG", "config.yaml"),
        os.environ.get("DB_PATH", "data/garimpo.db"),
    )
    if cmd == "run":
        g.loop()
    elif cmd == "once":
        g.rodada()
    elif cmd == "saude":
        g.print_saude()
    elif cmd == "stats":
        g.print_stats(int(argv[2]) if len(argv) > 2 else 30)
    elif cmd == "resumo":
        if argv[2:] == ["--simular"]:
            print(g.montar_resumo())
        elif argv[2:]:
            raise SystemExit("Uso: resumo [--simular]")
        else:
            g.enviar_resumo()
    elif cmd == "testar":
        loja = get_store(argv[2]) if len(argv) >= 4 else None
        if loja is None:
            print(f"Uso: python -m garimpo testar <{'|'.join(STORES)}|vtex:dominio> \"termo\"")
            sys.exit(1)
        ofertas = loja.fetch(g.session, argv[3], max_pages=1)
        for o in sorted(ofertas, key=lambda o: o.preco_ref):
            flags = ("" if o.available else " [esgotado]") + (" [open box]" if o.openbox else "")
            cartao = "só à vista" if o.so_pix else brl(o.price_parcelado)
            print(f"{cartao:>14} | {brl(o.price_avista):>14} | {o.seller[:18]:18} | {o.name[:80]}{flags}")
        print(f"\n{quantidade(len(ofertas), 'oferta')} (parcelado | à vista | vendedor | nome)")
    elif cmd == "test-telegram":
        ok = g.tg.send("⛏️ Garimpo conectado!")
        print("✅ Mensagem enviada ao Telegram." if ok else "❌ Não foi possível enviar. Veja o erro acima.")
        sys.exit(0 if ok else 1)
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv)