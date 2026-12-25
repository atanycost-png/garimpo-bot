"""Homologação conjunta em base descartável; somente leitura no YAML original."""
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import yaml
from garimpo.__main__ import Garimpo, load_config
from garimpo.regras_radar import consultas
from garimpo.telegram import Telegram


def contar_diretas(g, tg):
    """Conte chamadas por origem sem depender do texto nem do horário do resumo."""
    inicio = tg.call_count
    totais = {'saude': 0, 'resumo': 0}

    def medir(metodo, categoria):
        def chamar(*args, **kwargs):
            antes = tg.call_count
            resultado = metodo(*args, **kwargs)
            totais[categoria] += tg.call_count - antes
            return resultado
        return chamar

    with patch.object(g, '_ok', medir(g._ok, 'saude')), \
            patch.object(g, '_falhou', medir(g._falhou, 'saude')), \
            patch.object(g, 'talvez_resumo', medir(g.talvez_resumo, 'resumo')):
        g.rodada()
    return tg.call_count - inicio - sum(totais.values()), totais['saude'], totais['resumo']


def main(extra=None, relatorio=None):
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

    if extra:
        assert not dados['produtos'].keys() & extra.keys()
        dados['produtos'].update(extra)

    with tempfile.TemporaryDirectory() as pasta, patch.object(Telegram, 'send', return_value=True) as tg, \
            patch('requests.Session.post', side_effect=AssertionError('POST desativado')) as post:
        cfg = Path(pasta) / 'ensaio.yaml'
        banco = str(cfg.with_suffix('.db'))
        cfg.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False))
        g = Garimpo(str(cfg), banco)
        db = g.db.conn
        assert [(p.key,p.manual_limits,p.auto) for p in antigos] == [(p.key,p.manual_limits,p.auto) for p in g.produtos[:len(antigos)]]
        assert len(g.produtos) == len(antigos) + len(extra or {})
        assert g.radar.ativo and not g.radar.cfg.get('avisar_primeira_rodada')
        diretas = {(p.key, loja) for p in g.produtos for loja in p.buscas}
        radar = consultas(g.radar.buscas)
        assert all(k[0] != 'Promobit' for k in radar)
        print('Consultas previstas:', len(diretas), 'diretas;', len(radar), 'radar | limites preservados')
        print('Paralelismo:', g.geral['lojas_simultaneas'], '| intervalos (min):',
              g.geral['intervalo_minutos'], g.radar.intervalo / 60)
        inicio = time.monotonic()
        ofertas, saude, resumo = contar_diretas(g, tg)
        duracao = time.monotonic() - inicio
        print('Direto (s):', round(duracao, 2), '| margem nominal (s):', round(g.geral['intervalo_minutos']*60-duracao, 2))
        print('Mensagens diretas simuladas:', tg.call_count, '| ofertas:', ofertas,
              '| saúde:', saude, '| partes do resumo:', resumo)
        tg.reset_mock()
        def historico():
            return [tuple(r) for r in db.execute('SELECT * FROM observacoes ORDER BY rowid')]
        antes = historico()
        for row in db.execute('SELECT produto, COUNT(*), MIN(preco_avista), MIN(CASE WHEN so_pix=0 THEN preco_parcelado END) FROM observacoes GROUP BY produto'):
            print('Direto | produto, observações, mínimos vista/cartão:', *row)
        for row in db.execute("SELECT produto, vendedor, preco_parcelado FROM observacoes WHERE loja='amazon' AND so_pix=0"):
            print('Amazon cartão:', *row)
        saude = g.db.saude()
        faltam = diretas - {(r['produto'],r['loja']) for r in saude}
        erros = [(r['produto'],r['loja'],r['estado']) for r in saude if r['estado'] not in ('ok','vazio')]
        print('Direto | sem tentativa:', sorted(faltam), '| falhas ou parciais:', erros)
        inicio = time.monotonic()
        g.radar.rodada()
        print('Radar (s):', round(time.monotonic()-inicio, 2))
        print('Alertas simulados do radar:', tg.call_count)
        tg.assert_not_called()
        post.assert_not_called()
        assert antes == historico(), 'Radar alterou observações diretas'
        if relatorio:
            relatorio(g)
        g.session.close()
        db.close()
        with closing(sqlite3.connect(banco)) as con:
            estados = con.execute('SELECT consulta,estado,quantidade FROM radar_saude ORDER BY consulta').fetchall()
            for chave, estado, qtd in estados:
                fonte, loja, termo, *_ = json.loads(chave)
                print('Radar:', fonte, loja, termo, estado, qtd)
            for linha in con.execute('SELECT fonte, COUNT(*), COUNT(DISTINCT loja) FROM radar_ofertas GROUP BY fonte'):
                print('Fonte, candidatos, lojas:', *linha)
            print('Diretas registradas:', len(antes), '| candidatos radar:', con.execute('SELECT COUNT(*) FROM radar_ofertas').fetchone()[0])
            assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            print('Histórico direto intacto | SQLite OK | primeira rodada radar silenciosa | envios reais: 0')
            completa = not faltam and not erros and len(estados)==len(radar) and all(r[1] in ('ok','vazio') for r in estados)
            print('Cobertura das consultas:', 'completa' if completa else 'parcial')

if __name__ == '__main__':
    main()
