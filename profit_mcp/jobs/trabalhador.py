"""Processo próprio de um job: continua mesmo que o cliente MCP feche.

    python -X utf8 -m profit_mcp.jobs.trabalhador <job_id>

Só o servidor inicia. O estado sai em experimentos/jobs/<id>.json.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
from pathlib import Path

ES_CONTINUOUS, ES_SYSTEM, ES_DISPLAY = 0x80000000, 0x1, 0x2


def _log(job_id: str):
    """Sem console: tudo que seria impresso vai para o .log do job."""
    pasta = Path(__file__).resolve().parent.parent.parent / "experimentos" / "jobs"
    sys.stdout = sys.stderr = open(pasta / f"{job_id}.log", "a", encoding="utf-8", buffering=1)


def main(job_id: str) -> int:
    _log(job_id)
    from .. import servidor  # configura o log e dá acesso ao banco
    from ..profit.conector import conectar
    from . import replay_dia

    job = replay_dia.ler(job_id)
    if job is None or job.status != "iniciando" or job.pid:
        return 2
    job.pid = os.getpid()
    replay_dia.registrar(job)
    # sem isto o PC dorme no meio do pregão e o clique do play falha com a tela apagada
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM | ES_DISPLAY)
    try:
        conectar(pid=job.pid_profit)
        pasta = servidor._pasta_experimento(job.experimento)
    except Exception as e:
        replay_dia.falhar(job, e)
        return 1
    # fora da thread principal: nela o pywinauto já fixou outro modo de COM
    t = threading.Thread(target=replay_dia._rodar, args=(
        job, pasta, lambda arq, exp=None: servidor._importar_export(exp or job.experimento, arq)))
    t.start()
    t.join()
    final = replay_dia.ler(job_id)
    if final and final.status in replay_dia.ATIVOS:
        replay_dia.falhar(job, RuntimeError("o teste parou sem registrar o motivo"))
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isalnum():
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
