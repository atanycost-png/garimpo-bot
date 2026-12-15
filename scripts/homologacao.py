"""Ensaio de 24 h. Host: python3 scripts/homologacao.py. Sem acesso de escrita à produção."""
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

NOME = 'garimpo-hml-24h'


class Fim(BaseException):
    pass


def destino(valor, atuais):
    if not re.fullmatch(r'-[1-9][0-9]{1,18}', valor) or valor in atuais:
        raise ValueError('destino inválido ou já usado')
    return valor


def validar_grupo(grupo, chat, total):
    if (str(grupo.get('id')) != chat or grupo.get('type') not in ('group', 'supergroup')
            or grupo.get('username') or grupo.get('active_usernames')
            or grupo.get('title') != 'Garimpo Teste' or total != 2):
        raise ValueError('grupo não autorizado')


def conferir(token, chat):
    import requests
    def api(metodo):
        r = requests.post(f'https://api.telegram.org/bot{token}/{metodo}', json={'chat_id': chat},
                          timeout=15, allow_redirects=False)
        if r.status_code != 200 or r.json().get('ok') is not True:
            raise ValueError('chat não confirmado')
        return r.json()['result']
    validar_grupo(api('getChat'), chat, api('getChatMemberCount'))


def rodar(pasta, token, chat, horario='21:00'):
    import yaml
    from garimpo.__main__ import Garimpo
    from garimpo.telegram import Telegram
    os.environ.update(TELEGRAM_TOKEN=token, TELEGRAM_CHAT_ID=chat, TELEGRAM_RADAR_CHAT_ID=chat)
    cpu = 'Core i5-12400F'
    cfg = dict(geral=dict(paginas=1, intervalo_minutos=15, resumo_diario=horario),
               produtos={'intel': dict(nome=cpu, cpu=cpu, buscas={'kabum': [cpu]}, auto=False,
                                       radar=dict(ativo=True, fontes=['hardwarebarato']))},
               radar=dict(ativo=True, intervalo_minutos=15, avisar_primeira_rodada=True))
    config = pasta / 'teste.yaml'
    config.write_text(yaml.safe_dump(cfg))
    banco = pasta / 'teste.db'
    g = Garimpo(str(config), str(banco))
    enviar = Telegram.send
    inicio = time.monotonic()
    limite = inicio + 86400
    def aviso(tg, text):
        if tg.chat_id != chat or time.monotonic() >= limite:
            return False
        tag = '[TESTE 24H] '
        ok = enviar(tg, text if text.startswith(tag) else tag + text)
        print('Telegram:', 'confirmado' if ok else 'falhou', flush=True)
        return ok
    def parar(*_):
        raise Fim
    signal.signal(signal.SIGALRM, parar)
    signal.signal(signal.SIGTERM, parar)
    signal.alarm(86400)
    try:
        with patch.object(Telegram, 'send', aviso):
            if not g.tg.send('Início do Garimpo. Banco isolado; preços do radar não confirmados.'):
                raise ValueError('Telegram indisponível')
            print('INICIADO |', time.strftime('%F %T'), flush=True)
            g.loop()
    except Fim:
        print('Duração (s):', int(time.monotonic()-inicio))
        g.print_saude()
        db = g.db.conn
        for tabela in ['observacoes','radar_ofertas','radar_eventos','radar_pendentes']:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (tabela,)).fetchone():
                print(tabela, db.execute('SELECT COUNT(*) FROM '+tabela).fetchone()[0])
        print('Último resumo confirmado:', g.db.get_meta('ultimo_resumo'))
        print('Integridade:', db.execute('PRAGMA integrity_check').fetchone()[0])
        print('ENCERRADO', flush=True)
    finally:
        signal.alarm(0)
        g.db.conn.close()
        g.session.close()


def interno():
    import logging
    sys.path.insert(0, '/app')
    pasta = Path('/ensaio')
    segredo = pasta / '.entrada'
    token, chat = json.loads(segredo.read_text())
    segredo.unlink()
    try:
        conferir(token, chat)
    except Exception:
        sys.exit('Grupo não confirmado. Confira ID, nome, privacidade, membros e conexão.')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    rodar(pasta, token, chat)


def host():
    base = Path(__file__).resolve().parents[1]
    os.chdir(base)
    def saida(*args):
        return subprocess.check_output(args, text=True).strip()
    if saida('git','status','--porcelain','--untracked-files=no'):
        sys.exit('Há alterações locais rastreadas. Não vou iniciar.')
    if saida('docker','ps','-a','--filter','name=^/'+NOME+'$','-q'):
        sys.exit('Já existe um ensaio. Confira docker ps -a.')
    # O resultado do inspect fica apenas em memória; não imprimir nem gravar o .env.
    dados = json.loads(saida('docker','inspect','--type','container','--format','{{json .Config.Env}}','garimpo'))
    env = dict(item.split('=', 1) for item in dados if '=' in item)
    token = env.get('TELEGRAM_TOKEN','').strip()
    atuais = [env.get(k,'').strip() for k in ('TELEGRAM_CHAT_ID','TELEGRAM_RADAR_CHAT_ID')]
    if not token or not re.fullmatch(r'-?[1-9][0-9]*', atuais[0]):
        sys.exit('Não foi possível validar o bot e o destino da produção.')
    chat = destino(input('ID numérico negativo do grupo privado Garimpo Teste: ').strip(), atuais)
    imagem = 'garimpo-teste:hml-' + saida('git','rev-parse','--short','HEAD')
    subprocess.run(['docker','build','-q','-t',imagem,'.'],check=True)
    pasta = Path(tempfile.mkdtemp(prefix='garimpo-hml-',dir=Path.home())).resolve()
    log = pasta/'resultado.txt'
    print('Relatório:',log,flush=True)
    segredo = pasta/'.entrada'
    try:
        segredo.write_text(json.dumps([token,chat]))
        segredo.chmod(0o600)
        subprocess.run(['docker','run','-d','--rm','--name',NOME,'--read-only','--tmpfs','/tmp',
                        '--user',f'{os.getuid()}:{os.getgid()}', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                        '-v',f'{pasta}:/ensaio','-v',f'{Path(__file__).resolve()}:/app/hml.py:ro',
                        imagem,'sh','-c','exec python -u /app/hml.py --interno > /ensaio/resultado.txt 2>&1'],check=True)
        for _ in range(55):
            if log.exists() and 'INICIADO |' in log.read_text():
                print('Ensaio iniciado. Pode fechar o terminal. Após 24 h, envie apenas resultado.txt.')
                return
            if log.exists() and ('Grupo não confirmado' in log.read_text() or 'Interrompido:' in log.read_text()):
                break
            time.sleep(1)
        sys.exit('Início não confirmado. Confira o relatório antes de tentar novamente.')
    finally:
        segredo.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--interno']:
            interno()
        elif len(sys.argv) == 1:
            host()
        else:
            sys.exit('Uso: python3 scripts/homologacao.py')
    except Exception as exc:
        sys.exit('Interrompido: ' + type(exc).__name__ + '. Confira grupo, ID e Docker.')
