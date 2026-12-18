"""Job: rodar um ou mais dias de Replay sem intervenção e exportar o relatório.

Roda num processo próprio (trabalhador.py): fechar o Claude não mata o teste. A
ferramenta *_iniciar devolve logo o job_id. O estado vai para experimentos/jobs/<id>.json
a cada passo e o pedido de cancelamento é o arquivo <id>.cancelar ao lado.

Por dia: (finaliza o dia anterior) → data → Requisitar → liga as estratégias →
play → horário de fim → pausa replay e estratégias → exporta → importa só as
operações daquela data (o relatório pode trazer os dias anteriores junto).
Um dia com erro (ex.: sem dados) é marcado e o lote segue, se o Profit estiver
seguro e sem caixa aberta; 3 erros seguidos interrompem o lote.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

log = logging.getLogger("profit_mcp.jobs")

PASTA_JOBS = Path(__file__).resolve().parent.parent.parent / "experimentos" / "jobs"

INTERVALO = 5.0          # s entre verificações
CHECAR_MODO_A_CADA = 60  # s entre confirmações de modo (OCR ~1 s)
RELOGIO_PARADO = 60.0    # s reais com relógio parado e status Executando = travou
RECUO_MEIA_NOITE = 3600  # s de recuo do relógio do replay que contam como virada do dia
# O Relatório de Performance mostra só a sessão de replay atual filtrada pela data REAL
# ("Hoje"): um dia que atravessa a meia-noite real sai vazio (visto 13/12/2026 00:08).
DURACAO_DIA_PADRAO = 65 * 60  # s reais por dia a 10x (08:55–18:30 levou ~58 min)
MARGEM_MEIA_NOITE = 10 * 60


def _segundos(horario: str) -> int:
    h, m, s = (int(x) for x in horario.split(":"))
    return h * 3600 + m * 60 + s


def segundos_ate_meia_noite(agora: datetime) -> float:
    return 86400 - (agora.hour * 3600 + agora.minute * 60 + agora.second)
# Medido em 09/12/2026: o replay não para sozinho no fim do pregão — o relógio corre
# até 23:59 com status "Executando". O fim do dia é sempre o horario_fim.


@dataclass
class ResultadoDia:
    data: str
    status: str = "pendente"   # pendente, rodando, concluido, erro, cancelado
    motivo_fim: Optional[str] = None
    horario_final: Optional[str] = None
    arquivo: Optional[str] = None
    importacao: Optional[str] = None


@dataclass
class EstadoJob:
    id: str
    data: str                 # dia em andamento
    experimento: str
    velocidade: float
    horario_fim: str
    exportar: bool
    datas: List[str] = field(default_factory=list)
    estrategias: List[str] = field(default_factory=list)
    ativo_estrategia: str = ""
    aceitar_aviso: bool = False
    ativo_replay: str = ""    # "" = não mexe; raiz (WIN, WDO...) = contrato da data; ou ticker
    dias: List[ResultadoDia] = field(default_factory=list)
    status: str = "iniciando"  # iniciando, carregando, rodando, exportando, concluido, cancelado, erro
    horario: Optional[str] = None
    progresso_replay: Optional[str] = None
    motivo_fim: Optional[str] = None
    erro: Optional[str] = None
    arquivo: Optional[str] = None
    resultado_importacao: Optional[str] = None
    inicio: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    fim: Optional[str] = None
    eventos: List[str] = field(default_factory=list)
    alertas: List[str] = field(default_factory=list)  # o usuário precisa saber
    # estratégia → experimento, quando cada uma tem o seu (cada carteira exporta à parte)
    experimentos: Dict[str, str] = field(default_factory=dict)
    pid: Optional[int] = None         # processo do trabalhador
    pid_profit: Optional[int] = None  # instância fixa (regra 2)


ATIVOS = ("iniciando", "carregando", "rodando", "exportando")
TEMPO_PARA_NASCER = 60  # s até o trabalhador gravar o pid


class _Cancelamento:
    """Pedido de cancelamento por arquivo: atravessa processos."""

    def __init__(self, job_id: str):
        self.arquivo = PASTA_JOBS / f"{job_id}.cancelar"

    def is_set(self) -> bool:
        return self.arquivo.exists()

    def set(self):
        self.arquivo.touch()


_cancelar: Dict[str, _Cancelamento] = {}
_lock = threading.Lock()


def registrar(job: EstadoJob):
    _cancelar[job.id] = _Cancelamento(job.id)
    _salvar(job)


def falhar(job: EstadoJob, e: Exception):
    job.status, job.erro = "erro", f"{type(e).__name__}: {e}"
    job.fim = datetime.now().isoformat(timespec="seconds")
    _evento(job, f"erro: {job.erro}")


def ler(job_id: str) -> Optional[EstadoJob]:
    """Estado gravado, como está no arquivo."""
    if not re.fullmatch(r"[0-9a-f]{8}", job_id):
        return None
    arq = PASTA_JOBS / f"{job_id}.json"
    for _ in range(5):  # o trabalhador pode estar trocando o arquivo agora
        try:
            d = json.loads(arq.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return None
        except (PermissionError, ValueError):
            time.sleep(0.1)
    else:
        return None
    so = lambda classe, x: {k: v for k, v in x.items() if k in {f.name for f in fields(classe)}}
    d["dias"] = [ResultadoDia(**so(ResultadoDia, x)) for x in d.get("dias", [])]
    try:
        return EstadoJob(**so(EstadoJob, d))
    except TypeError:  # arquivo de uma versão antiga, sem campos obrigatórios
        return None


def _vivo(pid: Optional[int]) -> bool:
    if not pid:
        return False
    from ..profit.conector import _executavel
    return "python" in os.path.basename(_executavel(pid)).lower()


def obter(job_id: str) -> Optional[EstadoJob]:
    """Estado do job; se o processo morreu no meio, status "interrompido"."""
    job = ler(job_id)
    if job is None or job.status not in ATIVOS or _vivo(job.pid):
        return job
    idade = (datetime.now() - datetime.fromisoformat(job.inicio)).total_seconds()
    if not job.pid and idade < TEMPO_PARA_NASCER:
        return job
    job.status = "interrompido"
    job.erro = ("o processo do teste terminou sem concluir (PC desligado ou reiniciado?). "
                "O replay e a estratégia podem ter ficado ligados no Profit")
    return job


def _recentes() -> List[str]:
    if not PASTA_JOBS.exists():
        return []
    arqs = sorted(PASTA_JOBS.glob("*.json"), key=lambda a: a.stat().st_mtime, reverse=True)
    return [a.stem for a in arqs]


def ultimo(com_horario: bool = False) -> Optional[EstadoJob]:
    return next((j for i in _recentes()
                 if (j := obter(i)) and (j.horario or not com_horario)), None)


def job_ativo() -> Optional[EstadoJob]:
    # o ativo regrava o arquivo a cada poucos segundos: está sempre entre os mais recentes
    return next((j for i in _recentes()[:5] if (j := obter(i)) and j.status in ATIVOS), None)


def cancelar(job_id: str) -> bool:
    job = obter(job_id)
    if not job or job.status not in ATIVOS:
        return False
    _Cancelamento(job_id).set()
    return True


def _salvar(job: EstadoJob):
    PASTA_JOBS.mkdir(parents=True, exist_ok=True)
    tmp = PASTA_JOBS / f"{job.id}.tmp"
    tmp.write_text(json.dumps(asdict(job), ensure_ascii=False, indent=2), encoding="utf-8")
    for tentativa in range(10):  # quem lê segura o arquivo por um instante no Windows
        try:
            os.replace(tmp, PASTA_JOBS / f"{job.id}.json")
            return
        except PermissionError:
            time.sleep(0.1)
    log.warning("job %s: não consegui gravar o estado", job.id)


def _evento(job: EstadoJob, texto: str):
    job.eventos.append(f"{datetime.now():%H:%M:%S} {texto}")
    log.info("job %s: %s", job.id, texto)
    _salvar(job)


def iniciar(datas: List[str], experimento: str, velocidade: float, horario_fim: str,
            exportar: bool,
            estrategias: Optional[List[str]] = None, ativo_estrategia: str = "",
            aceitar_aviso: bool = False, ativo_replay: str = "",
            experimentos: Optional[Dict[str, str]] = None) -> EstadoJob:
    """Dispara o processo do job. Exige conexão: o job usa essa mesma instância."""
    from ..profit.conector import exigir_conexao
    if not datas:
        raise RuntimeError("Informe ao menos uma data")
    if len(set(datas)) != len(datas):
        raise RuntimeError("Datas repetidas no lote")
    job = EstadoJob(id=uuid.uuid4().hex[:8], data=datas[0], experimento=experimento,
                    velocidade=velocidade, horario_fim=horario_fim, exportar=exportar,
                    datas=list(datas), estrategias=list(estrategias or []),
                    ativo_estrategia=ativo_estrategia, aceitar_aviso=aceitar_aviso,
                    ativo_replay=ativo_replay.strip(),
                    experimentos=dict(experimentos or {}),
                    dias=[ResultadoDia(d) for d in datas],
                    pid_profit=exigir_conexao().pid)
    with _lock:
        ativo = job_ativo()
        if ativo:
            raise RuntimeError(f"Já há um job de replay rodando ({ativo.id})")
        _salvar(job)
    try:
        _abrir_processo(job.id)
    except OSError as e:
        falhar(job, e)
        raise RuntimeError(f"Não consegui iniciar o processo do job: {e}")
    if not _esperar_nascer(job.id):
        falhar(job, RuntimeError("o processo do teste não respondeu"))
        raise RuntimeError("O processo do teste não iniciou: veja experimentos/jobs/"
                           f"{job.id}.log")
    return job


def _abrir_processo(job_id: str):
    """Abre o trabalhador fora do "job object" do cliente MCP, que ao fechar mata todos os
    filhos: o teste leva horas e precisa continuar. Quem o para é job_cancelar."""
    raiz = str(Path(__file__).resolve().parent.parent.parent)
    args = ["-X", "utf8", "-m", "profit_mcp.jobs.trabalhador", job_id]
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
             | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    try:
        subprocess.Popen([sys.executable, *args], cwd=raiz, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
        return
    except PermissionError:
        pass  # o cliente não deixa sair: pede ao Explorer do próprio usuário
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        mesa = win32com.client.Dispatch("Shell.Application").Windows().FindWindowSW(
            0, 0, 8, 0, 1)  # SWC_DESKTOP, SWFO_NEEDDISPATCH
        mesa.Document.Application.ShellExecute(
            sys.executable, subprocess.list2cmdline(args), raiz, "open", 0)
    except Exception as e:
        raise OSError(f"o Windows não abriu o processo do teste ({type(e).__name__})")
    finally:
        pythoncom.CoUninitialize()


def _esperar_nascer(job_id: str) -> bool:
    fim = time.time() + TEMPO_PARA_NASCER
    while time.time() < fim:
        j = ler(job_id)
        if j and (j.pid or j.status not in ATIVOS):
            return True
        time.sleep(0.3)
    return False


def _rodar(job: EstadoJob, pasta: Path, importar: Callable[[Path], str]):
    import comtypes  # UIA (pywinauto) precisa de COM nesta thread
    comtypes.CoInitialize()
    try:
        _executar(job, pasta, importar)
    except Exception as e:  # qualquer falha: para, registra e deixa o replay pausado
        job.status = "erro"
        job.erro = f"{type(e).__name__}: {e}"
        for d in job.dias:
            if d.status == "rodando":
                d.status = "erro"
        _evento(job, f"erro: {job.erro}")
        _pausar_seguro(job)
    finally:
        job.fim = datetime.now().isoformat(timespec="seconds")
        _salvar(job)
        comtypes.CoUninitialize()


def _pausar_seguro(job: Optional["EstadoJob"] = None):
    from ..profit.replay import replay_pause
    try:
        replay_pause()
    except Exception:
        pass
    if job is not None:
        _pausar_estrategia(job)


def _pausar_estrategia(job: "EstadoJob", tentativas: int = 3):
    """Pausa as instâncias que o job iniciou (sem zerar posição). Se não conseguir, deixa
    um alerta: estratégia ligada não pode passar por "tudo certo"."""
    from ..profit.automacao import pausar_estrategia
    for nome in job.estrategias:
        alerta = f"a estratégia {nome} pode ter ficado LIGADA no Replay: pause no Profit"
        for n in range(1, tentativas + 1):
            try:
                r = pausar_estrategia(nome, job.ativo_estrategia)
                if alerta in job.alertas:
                    job.alertas.remove(alerta)
                _evento(job, f"estratégia {nome}: {r.status}")
                break
            except Exception as e:
                _evento(job, f"não pausou {nome} (tentativa {n} de {tentativas}): "
                             f"{type(e).__name__}: {e}")
                if n < tentativas:
                    time.sleep(2)
        else:
            if alerta not in job.alertas:
                job.alertas.append(alerta)
                _salvar(job)


def filtrar_dia(origem: Path, data: str, destino: Path) -> tuple:
    """Copia para `destino` o CSV só com as operações abertas em `data`.

    Devolve (mantidas, descartadas). Linhas antes do cabeçalho seguem iguais.
    """
    bruto = origem.read_bytes()
    # O Profit exporta em cp1252 com CRLF: manter a codificação, senão "Operação" quebra
    try:
        texto, cod = bruto.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        texto, cod = bruto.decode("cp1252", errors="replace"), "cp1252"
    linhas = texto.splitlines()
    i = next((k for k, l in enumerate(linhas) if l.startswith("Ativo;")), None)
    if i is None:
        destino.write_bytes(bruto)
        return 0, 0
    cab = linhas[i].split(";")
    col = cab.index("Abertura") if "Abertura" in cab else 1
    manter, fora = [], 0
    for l in linhas[i + 1:]:
        campos = l.split(";")
        if len(campos) > col and campos[col].strip().startswith(data):
            manter.append(l)
        elif l.strip():
            fora += 1
    destino.write_bytes(("\r\n".join(linhas[:i + 1] + manter) + "\r\n").encode(cod))
    return len(manter), fora


def _caixa_aberta() -> Optional[str]:
    """Texto (OCR) de uma caixa/diálogo aberto no Profit, ou None. Não clica."""
    from ..profit.conector import exigir_conexao
    from ..profit.ocr import ler_texto
    from ..profit.relatorio import _caixas_profit, _dialogos
    conn = exigir_conexao()
    abertas = _caixas_profit(conn) or _dialogos(conn)
    if not abertas:
        return None
    return (ler_texto(abertas[0]) or "(texto ilegível)").replace("\n", " ")[:200]


def _executar(job: EstadoJob, pasta: Path, importar: Callable[[Path], str]):
    from ..profit.estado import exigir_modo_seguro
    from ..profit.replay import SEM_DADOS, finalizar_replay, ler_estado_replay

    exigir_modo_seguro()
    _evento(job, f"modo confirmado; dias {', '.join(job.datas)}, {job.velocidade}x, "
                 f"fim {job.horario_fim}, estratégias {', '.join(job.estrategias) or '-'}")
    if ler_estado_replay().progresso != SEM_DADOS:
        raise RuntimeError("Replay já tem dados carregados; finalize antes de iniciar o job")

    seguidas = 0
    estimativa = DURACAO_DIA_PADRAO
    cancel = _cancelar[job.id]
    for n, dia in enumerate(job.dias):
        if cancel.is_set():  # o pedido pode chegar entre um dia e outro
            for d in job.dias[n:]:
                d.status = "cancelado"
            job.status = "cancelado"
            _evento(job, "cancelado")
            return
        if n > 0:  # descarrega o dia anterior (dados do próprio job)
            estado = ler_estado_replay()
            if estado.progresso != SEM_DADOS:
                finalizar_replay()
                _evento(job, f"dia {job.dias[n - 1].data} finalizado no painel")
        if not _esperar_meia_noite(job, estimativa):
            job.status = "cancelado"
            _evento(job, "cancelado")
            return
        job.data = dia.data
        dia.status = "rodando"
        _salvar(job)
        t0 = time.time()
        try:
            ok = _rodar_dia(job, dia, pasta, importar)
            if ok and dia.motivo_fim and "horário de fim" in dia.motivo_fim:
                estimativa = max(DURACAO_DIA_PADRAO, time.time() - t0)
        except LoteInterrompido:
            dia.status = "erro"
            raise
        except Exception as e:
            # Falha de um dia (sem dados, export, estratégia...) não derruba o lote,
            # desde que o Profit esteja num estado conhecido e seguro (regra 8).
            dia.status = "erro"
            dia.motivo_fim = f"{type(e).__name__}: {e}"
            _evento(job, f"erro no dia {dia.data}: {dia.motivo_fim}")
            _pausar_seguro(job)
            seguidas += 1
            _exigir_estado_para_seguir(job, seguidas)
            continue
        if not ok:
            dia.status = "cancelado"
            job.status = "cancelado"
            _evento(job, "cancelado")
            return
        dia.status = "concluido"
        seguidas = 0
        if job.alertas and n + 1 < len(job.dias):
            raise LoteInterrompido("; ".join(job.alertas) + ". Os dias seguintes não rodaram")

    job.status = "concluido"
    erros = sum(1 for d in job.dias if d.status == "erro")
    _evento(job, f"concluído: {len(job.dias) - erros} dia(s) ok"
                 + (f", {erros} com erro" if erros else ""))


MAX_ERROS_SEGUIDOS = 3


def _esperar_meia_noite(job: EstadoJob, estimativa: float) -> bool:
    """Se o dia não cabe antes da meia-noite real, espera a virada. False = cancelado."""
    falta = segundos_ate_meia_noite(datetime.now())
    if falta > estimativa + MARGEM_MEIA_NOITE:
        return True
    _evento(job, f"esperando a meia-noite real ({falta / 60:.0f} min): o relatório "
                 "perde as operações de um dia de replay que atravessa a virada")
    cancel = _cancelar[job.id]
    fim = time.time() + falta + 60
    while time.time() < fim:
        if cancel.is_set():
            return False
        time.sleep(INTERVALO)
    return True


class LoteInterrompido(RuntimeError):
    """Erro que vale para todos os dias (ex.: relatório na conta errada): para o lote."""


def _conferir_carteira_antes(job: EstadoJob):
    """Antes do primeiro dia: relatório na carteira de outra estratégia = horas perdidas."""
    if not (job.exportar and job.estrategias):
        return
    from ..profit.automacao import listar_automacoes
    from ..profit.relatorio import CERTA, OUTRA, carteira_do_relatorio
    nomes = [a.nome for a in listar_automacoes()]
    vistos = [carteira_do_relatorio(nome, nomes) for nome in job.estrategias]
    if any(s == CERTA for s, _ in vistos):
        if len(job.estrategias) > 1:
            _evento(job, "atenção: o relatório mostra só a carteira de uma das estratégias")
        return
    outra = next((n for s, n in vistos if s == OUTRA), None)
    if outra:
        raise LoteInterrompido(
            f"O Relatório de Performance está na carteira {outra}: escolha "
            f"'{job.estrategias[0]}' no seletor de conta do relatório (passo humano).")
    _evento(job, "não reconheci a carteira do Relatório de Performance")


def _conferir_conta_relatorio(job: EstadoJob, mantidas: int, so: Optional[str] = None):
    """Export vazio mas a grade mostra resultado da estratégia no dia = o Relatório de
    Performance está em outra conta. Seguir só geraria dias vazios."""
    if mantidas or not job.estrategias:
        return
    from ..profit.automacao import resultado_instancia, valores_nao_zero
    for nome in ([so] if so else job.estrategias):
        try:
            valores = valores_nao_zero(resultado_instancia(nome, job.ativo_estrategia))
        except Exception as e:
            _evento(job, f"não li o resultado de {nome} na grade: {type(e).__name__}: {e}")
            continue
        if valores:
            raise LoteInterrompido(
                f"Export de {job.data} sem operações, mas a grade mostra resultado de {nome} "
                f"({', '.join(valores)}): o Relatório de Performance está em outra conta. "
                "Troque a conta do relatório para a da automação (passo humano).")


def _exigir_sem_posicao(job: EstadoJob):
    """Antes de ligar as estratégias do dia: a instância [R] não pode ter posição
    herdada (o dia começaria com contratos de outro dia). Zerar é passo humano."""
    from ..profit.automacao import resultado_instancia, tem_posicao
    for nome in job.estrategias:
        if tem_posicao(resultado_instancia(nome, job.ativo_estrategia)):
            raise LoteInterrompido(
                f"A instância do Replay de {nome} está com posição aberta antes de "
                f"{job.data}: zere a posição no Profit (passo humano) e retome o lote.")


def _exigir_estado_para_seguir(job: EstadoJob, seguidas: int):
    """Depois do erro de um dia: só segue se o modo é seguro e não há caixa aberta."""
    from ..profit.estado import exigir_modo_seguro
    if seguidas >= MAX_ERROS_SEGUIDOS:
        raise RuntimeError(f"{seguidas} dias seguidos com erro: lote interrompido")
    caixa = _caixa_aberta()
    if caixa:
        raise RuntimeError(f"Caixa do Profit aberta depois do erro, deixada assim (regra 8): "
                           f"'{caixa}'")
    exigir_modo_seguro()


def _rodar_dia(job: EstadoJob, dia: ResultadoDia, pasta: Path,
               importar: Callable[[Path], str]) -> bool:
    """Roda um dia. False = cancelado."""
    from ..profit.estado import exigir_modo_seguro
    from ..profit.relatorio import exportar_operacoes
    from ..profit.replay import (
        CARREGANDO, definir_data, definir_velocidade, ler_estado_replay,
        replay_pause, replay_play, requisitar_insistindo,
    )

    cancel = _cancelar[job.id]
    job.motivo_fim = None
    if job.ativo_replay:
        from ..profit.replay import ativo_do_dia, definir_ativo
        contrato = ativo_do_dia(job.ativo_replay, job.data)
        definir_ativo(contrato)
        _evento(job, f"ativo do replay {contrato}")
        if job.estrategias:  # a instância [R] tem de estar no mesmo contrato
            job.ativo_estrategia = contrato
    definir_data(job.data)
    _evento(job, f"data definida {job.data}")

    job.status = "carregando"
    estado = requisitar_insistindo(lambda t: _evento(job, t))
    while estado.progresso == CARREGANDO:
        if cancel.is_set():
            _evento(job, "cancelado durante o carregamento")
            return False
        time.sleep(INTERVALO)
        estado = ler_estado_replay()
    _evento(job, f"dados carregados ({estado.progresso}, {estado.horario})")

    if job.estrategias:
        from ..profit.automacao import iniciar_estrategia
        _exigir_sem_posicao(job)
        for nome in job.estrategias:
            r = iniciar_estrategia(nome, job.ativo_estrategia, job.aceitar_aviso)
            if r.aviso_recusado:  # o mesmo código daria o mesmo aviso em todos os dias
                raise LoteInterrompido(f"Estratégia {nome} não iniciada, o Profit avisou "
                                       f"(respondi Não): {r.aviso_recusado} "
                                       "Para seguir mesmo assim, o usuário precisa decidir "
                                       "(aceitar_aviso=True)")
            _evento(job, f"estratégia {nome} {r.ativo} {r.periodo}: {r.status}")

    replay_play()
    definir_velocidade(job.velocidade)
    job.status = "rodando"
    _evento(job, f"rodando ({ler_estado_replay().progresso})")

    ultimo_horario, desde = None, time.time()
    ultimo_modo = time.time()
    while True:
        if cancel.is_set():
            replay_pause()
            _pausar_estrategia(job)
            estado = ler_estado_replay()
            job.horario, job.progresso_replay = estado.horario, estado.progresso
            _evento(job, f"cancelado em {job.horario}")
            return False
        caixa = _caixa_aberta()
        if caixa:
            raise RuntimeError(
                f"Diálogo do Profit durante o replay, deixado aberto (regra 8): '{caixa}'")
        if time.time() - ultimo_modo > CHECAR_MODO_A_CADA:
            exigir_modo_seguro()
            ultimo_modo = time.time()

        estado = ler_estado_replay()
        job.horario, job.progresso_replay = estado.horario, estado.progresso
        _salvar(job)

        if estado.horario and estado.horario >= job.horario_fim:
            job.motivo_fim = f"chegou ao horário de fim {job.horario_fim}"
            break
        # O relógio do replay segue correndo depois do pregão (visto até 23:59 sem
        # parar): se virar a meia-noite, o horário volta a 00:xx e nunca alcança o fim.
        # O replay às vezes recua alguns segundos (visto 10:42:10 → 10:42:00): só a
        # virada da meia-noite (recuo de horas) encerra o dia.
        if estado.horario and ultimo_horario \
                and _segundos(ultimo_horario) - _segundos(estado.horario) > RECUO_MEIA_NOITE:
            job.motivo_fim = f"relógio voltou de {ultimo_horario} para {estado.horario}"
            break
        if estado.play_habilitado is False:
            job.motivo_fim = f"Profit desabilitou play/pausa em {estado.horario}"
            break
        if not estado.em_execucao:
            job.motivo_fim = f"replay parou sozinho ({estado.progresso}, {estado.horario})"
            break
        if estado.horario != ultimo_horario:
            ultimo_horario, desde = estado.horario, time.time()
        elif time.time() - desde > RELOGIO_PARADO:
            job.motivo_fim = f"relógio parado em {estado.horario} há {RELOGIO_PARADO:.0f}s"
            break
        time.sleep(INTERVALO)

    try:
        replay_pause()
    except RuntimeError as e:  # botão desabilitado: segue para exportar mesmo assim
        _evento(job, f"não pausou: {e}")
    _pausar_estrategia(job)
    estado = ler_estado_replay()  # o status de antes da pausa ficaria velho no job
    job.horario, job.progresso_replay = estado.horario, estado.progresso
    dia.motivo_fim, dia.horario_final = job.motivo_fim, estado.horario
    _evento(job, f"fim do dia {job.data}: {job.motivo_fim} → {estado.progresso}")

    if job.exportar:
        job.status = "exportando"
        _salvar(job)
        base = f"operacoes_{job.data.replace('/', '-')}_{datetime.now():%H%M%S}"
        if not job.estrategias:
            arquivo = exportar_operacoes(pasta / f"{base}.csv")
            _importar_dia(job, dia, arquivo, base, pasta, importar, None)
        # o relatório aberto pela instância já vem na carteira dela: sem escolher conta,
        # e cada estratégia (cada carteira) sai num arquivo e num experimento próprios
        from ..profit.automacao import abrir_relatorio_da_instancia, fechar_janela
        resumo = []
        for nome in job.estrategias:
            exp = job.experimentos.get(nome, job.experimento)
            destino = _pasta_do(exp, pasta, job)
            rel = abrir_relatorio_da_instancia(nome, job.ativo_estrategia)
            try:
                arquivo = exportar_operacoes(destino / f"{base}.csv", rel=rel)
            finally:
                fechar_janela(rel)
            resumo.append(_importar_dia(job, dia, arquivo, base, destino, importar,
                                        nome if job.experimentos else None, exp))
        if resumo:
            job.resultado_importacao = dia.importacao = "\n".join(resumo)
        job.status = "rodando"
    return True


def _pasta_do(exp: str, padrao: Path, job: EstadoJob) -> Path:
    if exp == job.experimento:
        return padrao
    from .. import servidor
    return servidor._pasta_experimento(exp)


def _importar_dia(job: EstadoJob, dia: ResultadoDia, arquivo: Path, base: str, pasta: Path,
                  importar: Callable[..., str], nome: Optional[str],
                  exp: Optional[str] = None) -> str:
    do_dia = pasta / f"{base}_dia.csv"
    mantidas, fora = filtrar_dia(arquivo, job.data, do_dia)
    quem = f"{nome}: " if nome else ""
    _evento(job, f"{quem}exportado {arquivo.name}: {mantidas} operação(ões) de {job.data}"
                 + (f", {fora} de outras datas ignoradas" if fora else ""))
    job.arquivo, dia.arquivo = str(arquivo), str(arquivo)
    _conferir_conta_relatorio(job, mantidas, nome)
    texto = importar(do_dia, exp) if exp else importar(do_dia)
    job.resultado_importacao = dia.importacao = texto
    return texto
