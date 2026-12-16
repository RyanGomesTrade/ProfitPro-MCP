"""Leitura de cotações do Profit via DDE (Dynamic Data Exchange).

O Profit expõe um servidor DDE com o service "PROFITCHART" e topics
que são os ativos. Os items são os campos (ULT, ABE, MAX, MIN, etc.).

Requisitos: o Profit precisa estar rodando com DDE habilitado nas
preferências (confirmado na Fase 0).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import time
from typing import Dict, List, Optional

log = logging.getLogger("profit_mcp.dde")

DDEML = ctypes.windll.user32

APPCLASS_STANDARD = 0x00000000
CF_TEXT = 1
XCLASS_DATA = 0x2000
XTYP_REQUEST = 0x20B0
TIMEOUT_ASYNC = 0xFFFFFFFF
DMLERR_NO_ERROR = 0
CP_WINANSI = 1004

CAMPOS_PADRAO = ("ULT", "ABE", "MAX", "MIN", "FEC", "VOL", "NEG", "VAR", "VARP")

DdeInitialize = DDEML.DdeInitializeW
DdeUninitialize = DDEML.DdeUninitialize
DdeConnect = DDEML.DdeConnect
DdeDisconnect = DDEML.DdeDisconnect
DdeClientTransaction = DDEML.DdeClientTransaction
DdeCreateStringHandle = DDEML.DdeCreateStringHandleW
DdeFreeStringHandle = DDEML.DdeFreeStringHandle
DdeGetData = DDEML.DdeGetData
DdeFreeDataHandle = DDEML.DdeFreeDataHandle
DdeGetLastError = DDEML.DdeGetLastError

DDECALLBACK = ctypes.WINFUNCTYPE(
    ctypes.c_void_p,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong)


def _dde_callback(uType, uFmt, hconv, hsz1, hsz2, hdata, dwData1, dwData2):
    return 0


_callback_ref = DDECALLBACK(_dde_callback)


class ConexaoDDE:
    def __init__(self):
        self._inst = ctypes.c_ulong(0)
        self._conv = None
        self._topic = None

    def conectar(self, service: str = "PROFITCHART", topic: str = "WINZ26") -> bool:
        result = DdeInitialize(
            ctypes.byref(self._inst), _callback_ref,
            APPCLASS_STANDARD, 0)
        if result != DMLERR_NO_ERROR:
            log.error("DdeInitialize falhou: %d", result)
            return False

        hsz_service = DdeCreateStringHandle(self._inst, service, CP_WINANSI)
        hsz_topic = DdeCreateStringHandle(self._inst, topic, CP_WINANSI)

        self._conv = DdeConnect(self._inst, hsz_service, hsz_topic, None)

        DdeFreeStringHandle(self._inst, hsz_service)
        DdeFreeStringHandle(self._inst, hsz_topic)

        if not self._conv:
            err = DdeGetLastError(self._inst)
            log.warning("DdeConnect falhou para %s|%s (erro: %d)", service, topic, err)
            DdeUninitialize(self._inst)
            return False

        self._topic = topic
        log.info("DDE conectado: %s|%s", service, topic)
        return True

    def ler_campo(self, item: str) -> Optional[str]:
        if not self._conv:
            return None
        hsz_item = DdeCreateStringHandle(self._inst, item, CP_WINANSI)
        hdata = DdeClientTransaction(
            None, 0, self._conv, hsz_item, CF_TEXT, XTYP_REQUEST, 5000, None)
        DdeFreeStringHandle(self._inst, hsz_item)

        if not hdata:
            return None

        size = DdeGetData(hdata, None, 0, 0)
        if size <= 0:
            DdeFreeDataHandle(hdata)
            return None

        buf = ctypes.create_string_buffer(size)
        DdeGetData(hdata, buf, size, 0)
        DdeFreeDataHandle(hdata)

        try:
            return buf.value.decode("latin-1").strip()
        except Exception:
            return buf.raw[:size].decode("latin-1", errors="replace").strip()

    def ler_cotacao(self, campos: tuple = CAMPOS_PADRAO) -> Dict[str, Optional[str]]:
        return {c: self.ler_campo(c) for c in campos}

    def desconectar(self):
        if self._conv:
            DdeDisconnect(self._conv)
            self._conv = None
        if self._inst.value:
            DdeUninitialize(self._inst)
            self._inst = ctypes.c_ulong(0)

    def __del__(self):
        self.desconectar()


def ler_cotacao_rapida(ativo: str, campos: tuple = CAMPOS_PADRAO) -> Dict[str, Optional[str]]:
    """Conexão efêmera: conecta, lê e desconecta."""
    dde = ConexaoDDE()
    if not dde.conectar(topic=ativo):
        return {"erro": f"Não foi possível conectar DDE ao ativo {ativo}"}
    try:
        resultado = dde.ler_cotacao(campos)
        resultado["ativo"] = ativo
        return resultado
    finally:
        dde.desconectar()
