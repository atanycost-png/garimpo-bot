"""Prefixo do teste P3.6.5. Exclusivo para rodadas sequenciais no Linux."""
import resource
import time
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from functools import wraps
from unittest.mock import patch

from garimpo.__main__ import Garimpo, Product
from garimpo.stores import get_store


class Perfil:
    def __init__(self, relogio=time.monotonic):
        self.relogio = relogio
        self.pilha = []
        self.tempos = defaultdict(float)

    @contextmanager
    def etapa(self, nome):
        inicio = self.relogio()
        self.pilha.append(0.0)
        try:
            yield
        finally:
            total = self.relogio() - inicio
            self.tempos[nome] += total - self.pilha.pop()
            if self.pilha:
                self.pilha[-1] += total


def instrumentar(original):
    @wraps(original)
    def rodada(g):
        if g.geral.get('lojas_simultaneas', 1) != 1:
            raise ValueError('Perfil P3.7.1 requer coleta sequencial')
        p = Perfil()
        produto = ''
        with ExitStack() as stack:
            def medir(obj, atributo, categoria):
                fn = getattr(obj, atributo)

                @wraps(fn)
                def executar(*a, **kw):
                    nonlocal produto
                    if atributo == 'coletar':
                        produto = a[0].key
                    with p.etapa(categoria):
                        try:
                            return fn(*a, **kw)
                        except Exception as exc:
                            if categoria == 'Detalhe Amazon':
                                print('Detalhe não confirmado:', produto, type(exc).__name__,
                                      getattr(getattr(exc, 'response', None), 'status_code', '-'))
                            raise
                stack.enter_context(patch.object(obj, atributo, executar))

            for metodo, fn in vars(type(g.db)).items():
                if not metodo.startswith('_') and callable(fn):
                    medir(g.db, metodo, 'Banco/' + metodo)
            medir(g, 'coletar', 'Coleta restante')
            medir(g, 'talvez_resumo', 'Resumo')
            medir(g, '_mensagem', 'Mensagem')
            medir(g.tg, 'send', 'Envio simulado')
            medir(Product, 'matches', 'Filtro')
            medir(g.session, 'request', 'HTTP')
            medir(time, 'sleep', 'Pausas')
            for loja in sorted({nome for item in g.produtos for nome in item.buscas}):
                medir(get_store(loja), 'fetch', 'Coletor sem HTTP e pausas')
            medir(get_store('amazon'), 'fetch_product', 'Detalhe Amazon')
            cpu = time.process_time()
            with p.etapa('Rodada restante, incluindo decisões de alerta'):
                original(g)
            uso = resource.getrusage(resource.RUSAGE_SELF)
            print(f'CPU processo: {time.process_time()-cpu:.2f}s | pico RSS processo: {uso.ru_maxrss/1024:.1f} MiB')
            print('Tempos exclusivos (não somar à tabela por loja):')
            for nome, valor in sorted(p.tempos.items(), key=lambda par: -par[1]):
                print(f'{nome}: {valor:.3f}s')
            print(f'Total contabilizado: {sum(p.tempos.values()):.2f}s')
    return rodada


if __name__ == '__main__':
    Garimpo.rodada = instrumentar(Garimpo.rodada)
