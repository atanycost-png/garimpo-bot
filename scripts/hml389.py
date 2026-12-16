"""Ensaio isolado da main 78c659c. Usar via iniciar-hml389.sh."""
import hashlib
import logging
import os
import resource
import signal
import sqlite3
import threading
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import mean
from unittest.mock import patch

import yaml
from garimpo import __main__ as app, radar_auto
from garimpo.__main__ import load_config
from garimpo.regras_radar import consultas
from garimpo.telegram import Telegram


class Fim(BaseException):
    pass


def ensaio(destino, segundos=86400):
    for var in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_RADAR_CHAT_ID'):
        os.environ[var] = ''
    original = Path(os.environ['CONFIG'])
    _, antigos = load_config(str(original))
    dados = yaml.safe_load(original.read_text())
    dados['geral'].update(amazon_detalhes=True, lojas_simultaneas=3)
    for item in dados['produtos'].values():
        for loja in ('hardstore', 'ciapc', 'mainfostore'):
            item['buscas'].setdefault(loja, list(item['buscas']['amazon']))
        fontes = item['radar']['fontes']
        for fonte in ('boletando', 'setupbarato', 'promotech'):
            if fonte not in fontes:
                fontes.append(fonte)
        if item.get('cpu') and 'hardwarebarato' not in fontes:
            fontes.append('hardwarebarato')
    pasta = Path(destino)
    banco = pasta / 'teste.db'
    banco.touch(exist_ok=False)
    config = pasta / 'teste.yaml'
    config.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False))
    g = app.Garimpo(str(config), str(banco))
    assert [(p.key, p.manual_limits, p.auto) for p in antigos] == [
        (p.key, p.manual_limits, p.auto) for p in g.produtos]
    assert g.radar.ativo and not g.radar.cfg.get('avisar_primeira_rodada')
    assert (g.geral['intervalo_minutos'], g.radar.intervalo, g.geral['resumo_diario']) == (3, 900, '21:00')
    assert sum(len(p.buscas) for p in g.produtos) == 37 and len(consultas(g.radar.buscas)) == 14
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    inicio, cpu = time.monotonic(), time.process_time()
    fim = inicio + segundos
    parar = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: parar.set())
    tempos = {'direto': [], 'radar': []}
    contagem, vistos = Counter(), Counter()
    tentativas = {}
    local = threading.local()
    final_radar = threading.Event()

    # Mantém os dois loops originais e seu jitter. Só encurta a espera final.
    class Relogio:
        def __getattr__(self, nome):
            return getattr(time, nome)

        def sleep(self, prazo):
            if prazo < 15:  # pausas entre lojas não são o intervalo do loop
                return time.sleep(prazo)
            restante = fim - time.monotonic()
            if restante <= 0 or parar.wait(min(prazo, restante)) or time.monotonic() >= fim:
                raise Fim

    def simular(tg, texto):
        tipo = 'radar' if tg is not g.tg else getattr(local, 'tipo', 'oferta')
        chave = (tipo, hashlib.sha256(texto.encode()).hexdigest())
        contagem[tipo] += 1
        vistos[chave] += 1
        print(time.strftime('%F %T'), 'SIMULADO', tipo, chave[1][:16], 'ocorrência', vistos[chave])
        return True

    def classificar(metodo, tipo):
        def chamada(*args, **kwargs):
            local.tipo = tipo
            try:
                return metodo(*args, **kwargs)
            finally:
                local.tipo = 'oferta'
        return chamada

    def meta(chave, valor):
        if chave.startswith('amazon_detalhes:'):
            agora = time.time()
            anterior = tentativas.get(chave)
            print(time.strftime('%F %T'), chave, 'intervalo_s', round(agora-anterior, 2) if anterior else '-')
            tentativas[chave] = agora
        return gravar(chave, valor)

    def medir(nome, metodo):
        def rodada():
            t = time.monotonic()
            if t >= fim or parar.is_set():
                raise Fim
            tabela = 'saude_lojas' if nome == 'direto' else 'radar_saude'
            desde = int(time.time())
            metodo()
            duracao = time.monotonic() - t
            tempos[nome].append(duracao)
            with closing(sqlite3.connect(banco, timeout=30)) as db:
                estados = dict(db.execute(f'SELECT estado,count(*) FROM {tabela} WHERE tentativa>=? GROUP BY estado', (desde,)))
            print(time.strftime('%F %T'), nome, 'n='+str(len(tempos[nome])), 's', round(duracao, 2),
                  estados, 'cpu_s_acum', round(time.process_time()-cpu, 2), 'rss_pico_KiB',
                  resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, 'db_bytes', banco.stat().st_size)
        return rodada

    def radar():
        try:
            loop_radar()
        except Fim:
            pass
        finally:
            final_radar.set()

    gravar = g.db.set_meta
    loop_radar = g.radar.loop
    g.db.set_meta = meta
    g.rodada = medir('direto', g.rodada)
    g.radar.rodada = medir('radar', g.radar.rodada)
    g.radar.loop = radar
    g.talvez_resumo = classificar(g.talvez_resumo, 'resumo')
    g._ok = classificar(g._ok, 'saude')
    g._falhou = classificar(g._falhou, 'saude')
    with patch.object(Telegram, 'send', simular), patch('requests.Session.post', side_effect=AssertionError('POST proibido')) as post, \
            patch.object(app, 'time', Relogio()), patch.object(radar_auto, 'time', Relogio()):
        print('INICIADO', time.strftime('%F %T'), 'main 78c659c | 37 diretas, 14 radar | duração_s', segundos)
        try:
            g.loop()
        except Fim:
            interrompido = parar.is_set()
            parar.set()
            if not final_radar.wait(300):
                raise RuntimeError('Radar não encerrou')
        post.assert_not_called()
    for nome, amostras in tempos.items():
        print(nome, 'n='+str(len(amostras)), 'média_s', round(mean(amostras), 2) if amostras else '-',
              'máximo_s', round(max(amostras, default=0), 2))
    g.print_saude()
    db = g.db.conn
    for tabela in ('observacoes', 'radar_ofertas', 'radar_eventos', 'radar_pendentes'):
        print(tabela, db.execute('SELECT COUNT(*) FROM '+tabela).fetchone()[0])
    print('Amazon RTX cartão: amostras e mínimo', db.execute(
        "SELECT count(*),min(preco_parcelado) FROM observacoes WHERE produto='rtx-5060-ti-16gb' AND loja='amazon' AND so_pix=0").fetchone()[:])
    print('Último resumo simulado:', g.db.get_meta('ultimo_resumo'))
    print('Simulações', dict(contagem), 'textos repetidos para revisão', sum(n>1 for n in vistos.values()))
    integridade = db.execute('PRAGMA integrity_check').fetchone()[0]
    db.close()
    g.session.close()
    print('integridade='+integridade, 'envios_reais=0', 'duração_s', round(time.monotonic()-inicio, 2))
    if interrompido or integridade != 'ok' or not all(tempos.values()):
        raise SystemExit('INTERROMPIDO OU INCOMPLETO')
    print('FIM NORMAL', time.strftime('%F %T'))


if __name__ == '__main__':
    ensaio('/ensaio')
