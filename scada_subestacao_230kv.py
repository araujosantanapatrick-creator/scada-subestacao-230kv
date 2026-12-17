# -*- coding: utf-8 -*-
"""
Sistema Supervisório para simulação SCADA 230kV (Diário de um Comissionador)
Copyright (C) 2026 Patrick Araujo Santana

Este arquivo é parte do projeto scada-subestacao-230kv.
Este programa é um software livre: você pode redistribuí-lo e/ou modificá-lo
sob os termos da Licença Pública Geral GNU (GPLv3) conforme publicada pela
Free Software Foundation.
"""
import base64
import ipaddress
import json
import math
import os
import queue
import random
import socket
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog

import customtkinter as ctk

try:
    from goose_subscriber_bridge import (
        GooseSubscriberModule,
        resolve_goose_subscriber_exe_path,
    )
    GOOSE_SUBSCRIBER_IMPORT_ERROR = ""
except Exception as _goose_import_exc:
    GooseSubscriberModule = None
    resolve_goose_subscriber_exe_path = None
    GOOSE_SUBSCRIBER_IMPORT_ERROR = f"{type(_goose_import_exc).__name__}: {_goose_import_exc}"

try:
    from scl_export import export_scl_icd
    SCL_EXPORT_AVAILABLE = True
    SCL_EXPORT_IMPORT_ERROR = ""
except Exception as _scl_exc:
    export_scl_icd = None
    SCL_EXPORT_AVAILABLE = False
    SCL_EXPORT_IMPORT_ERROR = f"{type(_scl_exc).__name__}: {_scl_exc}"

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

try:
    from scapy.all import Ether, Raw, conf, get_if_addr, get_if_hwaddr, get_if_list, sendp
    try:
        from scapy.all import sendpfast as _scapy_sendpfast
        SENDPFAST_AVAILABLE = callable(_scapy_sendpfast)
    except Exception:
        _scapy_sendpfast = None
        SENDPFAST_AVAILABLE = False
    SCAPY_AVAILABLE = True
except Exception:
    conf = None
    get_if_addr = None
    get_if_hwaddr = None
    get_if_list = None
    sendp = None
    _scapy_sendpfast = None
    SENDPFAST_AVAILABLE = False
    SCAPY_AVAILABLE = False

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

C_MMS_EXE_NAME = "iec61850_mms_server.exe"
C_MMS_EXE_DEFAULT = C_MMS_EXE_NAME
UDP_BRIDGE_HOST = "127.0.0.1"
UDP_C_SERVER_PORT = 50102
UDP_PY_CMD_PORT = 50103
ANSI25_MAX_DELTA_V_PCT = 10.0
ANSI25_MAX_DELTA_F_HZ = 0.10
ANSI25_MAX_DELTA_ANGLE_DEG = 10.0
GOOSE_MULTICAST_MAC = "01:0c:cd:01:00:00"
SV_MULTICAST_MAC = "01:0c:cd:04:00:01"


def _clean_text(val) -> str:
    return str(val or "").replace("\ufffd", "").strip()


def _iter_scapy_iface_records():
    """Enumera interfaces Scapy/Npcap preservando o identificador NPF e metadados."""
    if not SCAPY_AVAILABLE:
        return []
    records = []
    seen = set()
    try:
        if conf is not None and getattr(conf, "ifaces", None):
            for key, iface_obj in conf.ifaces.items():
                dev = (getattr(iface_obj, "npf_name", None)
                       or getattr(iface_obj, "network_name", None) or str(key))
                desc = _clean_text(getattr(iface_obj, "description", None)
                                   or getattr(iface_obj, "name", None) or str(key))
                ip = str(getattr(iface_obj, "ip", None) or "").strip()
                mac = _clean_text(getattr(iface_obj, "mac", None))
                identity = str(dev).casefold()
                if dev and identity not in seen:
                    seen.add(identity)
                    records.append({"dev": str(dev), "description": desc, "ip": ip, "mac": mac})
    except Exception:
        pass
    try:
        for dev in (get_if_list() or []):
            if dev and str(dev).casefold() not in seen:
                seen.add(str(dev).casefold())
                records.append({"dev": str(dev), "description": _clean_text(dev), "ip": "", "mac": ""})
    except Exception:
        pass
    return records


def _iter_scapy_ifaces():
    """Wrapper legado: mantém a interface de retorno usada pelo restante do SCADA."""
    return [(r["dev"], r["description"], r["ip"]) for r in _iter_scapy_iface_records()]


def _resolve_scapy_iface(iface_name):
    if not SCAPY_AVAILABLE:
        return iface_name
    nome = _clean_text(iface_name)
    if not nome:
        return nome
    entries = _iter_scapy_ifaces()
    for dev, desc, _ip in entries:
        if nome == dev or nome.lower() == desc.lower():
            return dev
    low = nome.lower()
    for dev, desc, _ip in entries:
        combined = f"{dev} {desc}".lower()
        if low in combined:
            return dev
        if "vmnet8" in low and "vmnet8" in combined:
            return dev
        if "vmnet1" in low and "vmnet1" in combined:
            return dev
        if low in ("wi-fi", "wifi") and ("wi-fi" in combined or "wlan" in combined or "wireless" in combined):
            return dev
    return nome


def resolve_c_mms_exe_path() -> str:
    """Localiza o servidor C em _MEIPASS, dist, pasta-raiz do projeto ou build_mms."""
    candidates = []
    search_dirs = []

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if meipass:
            search_dirs.append(meipass)
        if exe_dir:
            search_dirs.extend((exe_dir, os.path.dirname(exe_dir)))
        # O EXE pode ser iniciado com o diretório de trabalho na raiz do projeto.
        search_dirs.append(os.getcwd())
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        search_dirs.extend((script_dir, os.path.join(script_dir, "build_mms")))

    # Mantém a ordem, elimina diretórios repetidos e registra cada um para busca de DLLs.
    unique_dirs = []
    for directory in search_dirs:
        if directory:
            directory = os.path.abspath(directory)
            if directory not in unique_dirs:
                unique_dirs.append(directory)

    for directory in unique_dirs:
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(directory)
            except (OSError, AttributeError):
                pass
        candidates.append(os.path.join(directory, C_MMS_EXE_NAME))
        candidates.append(os.path.join(directory, "build_mms", C_MMS_EXE_NAME))

    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    return ""


class SubstationSCADAApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Sistema SCADA / IEC 61850 - Subestação 230kV (Supervisório Completo)")
        self.geometry("1366x768")
        self.minsize(1024, 700)

        try:
            self.state("zoomed")
        except Exception:
            pass

        self.state_lock = threading.Lock()
        self.running = True
        # Fonte simulada local do barramento principal; inicia desenergizada.
        self.main_bus_energized = False
        self._main_thread_id = threading.get_ident()
        self._protocol_error_queue = queue.Queue()
        self._last_protocol_error = {}
        # Fila preserva todos os GOOSE recebidos; não descarta eventos
        # de 89BP/89T1 quando chegam próximos aos pacotes dsBay.
        self._pending_goose_events = queue.Queue()
        self._last_goose_st_num = {}

        self.bay_status = {
            "52L1": {"name": "Disjuntor 52L1 (Linha)", "closed": True, "voltage": 230.0, "poles": {"A": True, "B": True, "C": True}, "discrepancy": False, "current": 180.0, "latency": 3.2},
            "52L2": {"name": "Disjuntor 52L2 (Transferência)", "closed": False, "voltage": 230.0, "poles": {"A": False, "B": False, "C": False}, "discrepancy": False, "current": 0.0, "latency": 3.5},
            "89BP": {"name": "Seccionadora de Bypass (89BP)", "closed": False, "voltage": 230.0, "poles": {"A": False, "B": False, "C": False}, "discrepancy": False, "current": 0.0, "latency": 2.5},
            "89T1": {"name": "Seccionadora Terra (89T1)", "closed": False, "voltage": 230.0, "poles": {"A": False, "B": False, "C": False}, "discrepancy": False, "current": 0.0, "latency": 2.8}
        }

        self.transf_status = {
            "temp": 65.5,
            "current": 180.0,
            "voltage": 230.0,
            "latency": 3.0,
            "tap": 6,
            "rated_mva": 150.0,
            "secondary_kv": 13.8,
        }

        # Aplica a condição inicial da fonte: barra desligada = tensão/corrente nulas.
        self._recalc_electrical_state()

        self.freq_hz = 60.0
        self.freq_override_active = False
        self.freq_target_hz = 60.0
        self.phase_angle = 0.0

        self.sync_check = {
            "line_voltage_kv": 230.0,
            "transfer_voltage_kv": 230.0,
            "transfer_frequency_hz": 60.0,
            "line_phase_deg": 0.0,
            "transfer_phase_deg": 0.0,
        }

        self.prot_81 = {
            "81U_enabled": True,
            "81U_pickup": 59.50,
            "81U_delay": 0.50,
            "81U_timer": 0.0,
            "81U_pickup_active": False,
            "81U_tripped": False,
            "81O_enabled": True,
            "81O_pickup": 60.50,
            "81O_delay": 0.50,
            "81O_timer": 0.0,
            "81O_pickup_active": False,
            "81O_tripped": False,
        }

        self.goose_lock = threading.Lock()
        self.goose_st_num = 1
        self.goose_sq_num = 0
        self.goose_event_id = "ESTADO_INICIAL"
        self.goose_val_bool = True
        self.goose_last_change_ts = time.time()
        self.goose_switches = {
            "89BP": {"st_num": 1, "sq_num": 0, "closed": bool(self.bay_status["89BP"]["closed"])},
            "89T1": {"st_num": 1, "sq_num": 0, "closed": bool(self.bay_status["89T1"]["closed"])},
        }
        # Publicador GOOSE agregado dsBay: independente do heartbeat legado e do assinante.
        self.dsbay_goose_lock = threading.Lock()
        self.dsbay_goose_running = False
        self.dsbay_goose_thread = None
        self.dsbay_goose_st_num = 1
        self.dsbay_goose_sq_num = 0
        self.dsbay_goose_last_values = None
        self.dsbay_goose_tal_ms = 4000
        self.dsbay_goose_app_id = 0x0001
        self.dsbay_goose_dst_mac = "01:0c:cd:01:00:00"
        self.dsbay_goose_conf_rev = 1

        self.sv_lock = threading.Lock()
        self.sv_running = False
        self.sv_smp_cnt = 0
        self.sv_id = "SV_TR1_230KV"

        self.mms_lock = threading.Lock()
        self.mms_running = False
        self.mms_port_active = None
        self.mms_bind_ip = None
        self.mms_last_error = ""
        self._mms_sock = None
        self._restarting_mms = False
        self._c_mms_proc = None
        self._c_mms_log_thread = None
        self._udp_tx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp_rx_sock = None
        self._init_udp_cmd_listener()

        self.is_paused = False
        self.animation_toggle = False

        self.buffer_size = 120
        self.x_data = list(range(self.buffer_size))
        self.y_curr = [180.0 + random.uniform(-5, 5) for _ in range(self.buffer_size)]
        self.y_volt = [230.0 + random.uniform(-0.5, 0.5) for _ in range(self.buffer_size)]
        self.y_freq = [60.0 + random.uniform(-0.02, 0.02) for _ in range(self.buffer_size)]

        self.window_size = 30
        self.view_start = self.buffer_size - self.window_size

        self.cursor_x1 = self.buffer_size - 20
        self.cursor_x2 = self.buffer_size - 10

        self.network_adapters = self.discover_network_adapters()
        self.lista_interfaces = [item["name"] for item in self.network_adapters]
        if not self.lista_interfaces and SCAPY_AVAILABLE:
            self.lista_interfaces = list(dict.fromkeys(desc for _dev, desc, _ip in _iter_scapy_ifaces() if desc))
        if not self.lista_interfaces:
            self.lista_interfaces = ["Nenhuma interface encontrada"]

        default_iface = next((item["name"] for item in self.network_adapters if item.get("ipv4")), self.lista_interfaces[0])
        self.interface_selecionada = ctk.StringVar(value=default_iface)
        self._selected_iface_name = default_iface
        default_ip = self.resolve_interface_ipv4(default_iface)
        self.mms_ip_entry_value = ctk.StringVar(value=default_ip if default_ip else "")

        self.goose_subscriber = None
        self.goose_subscriber_import_error = GOOSE_SUBSCRIBER_IMPORT_ERROR

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.create_header()
        self.create_tabview()

        self.after(200, self._deferred_startup)
        self.after(1000, self.update_telemetry)

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # Drena callbacks de rede em pequenos lotes, sem bloquear a interface.
        self.after(50, self._drain_protocol_errors)

    def _deferred_startup(self):
        if not self.running:
            return

        # Gera o ICD antes de qualquer inicialização do assinante GOOSE.
        # O arquivo é gravado ao lado do executável do assinante.
        self.export_current_scl(ask_dialog=False)

        threading.Thread(target=self.start_mms_server, daemon=True).start()

        # O heartbeat legado permanece para os GOOSE dedicados 89BP/89T1.
        self.thread_goose_hb = threading.Thread(target=self._loop_heartbeat_goose, daemon=True)
        self.thread_goose_hb.start()
        self._publish_switch_goose(force_heartbeat=True)

        # Publica automaticamente o DataSet dsBay, incluindo 52L1 e 52L2.
        # O assinante já está configurado para APPID 0x0001 / gcb01 / dsBay;
        # exigir clique manual deixava os disjuntores sem publicação GOOSE.
        self.start_dsbay_goose_publisher()

        self.thread_sv = threading.Thread(target=self._loop_sampled_values, daemon=True)
        self.thread_sv.start()

        self.thread_udp_rx = threading.Thread(target=self._loop_udp_commands, daemon=True)
        self.thread_udp_rx.start()

    def _ui_call(self, callback, *args):
        if not self.running:
            return
        if threading.get_ident() == self._main_thread_id:
            callback(*args)
        else:
            self._protocol_error_queue.put(("__UI_CALLBACK__", (callback, args)))

    def _report_protocol_error(self, protocol, exc):
        message = f"{type(exc).__name__}: {exc}"
        if self._last_protocol_error.get(protocol) != message:
            self._last_protocol_error[protocol] = message
            self._protocol_error_queue.put((protocol, message))

    def _drain_protocol_errors(self):
        if not self.running:
            return

        # Processa os GOOSE em ordem de chegada. Uma variável única descartava
        # eventos quando dsBay, 89BP e 89T1 chegavam antes do próximo ciclo da GUI.
        goose_processed = 0
        while goose_processed < 100:
            try:
                pending_goose = self._pending_goose_events.get_nowait()
            except queue.Empty:
                break
            goose_processed += 1
            try:
                self._apply_goose_subscriber_event(pending_goose)
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                self._last_protocol_error["GOOSE-UI"] = message
                ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                line = f"[{ts}] [GOOSE-UI] FALHA ao aplicar evento recebido: {message}\n"
                if hasattr(self, "soe_box"):
                    self.log_soe(line)
                if hasattr(self, "alarm_box"):
                    self.log_alarm(line)

        # Limita o trabalho por ciclo para preservar a responsividade da GUI.
        processed = 0
        while processed < 100:
            try:
                protocol, message = self._protocol_error_queue.get_nowait()
            except queue.Empty:
                break
            processed += 1
            if protocol == "__UI_CALLBACK__":
                callback, args = message
                try:
                    if self.running:
                        callback(*args)
                except Exception as exc:
                    self._last_protocol_error["UI"] = f"{type(exc).__name__}: {exc}"
                continue
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            line = f"[{ts}] [{protocol}] ERRO: {message}\n"
            if hasattr(self, "alarm_box"):
                self.log_alarm(line)
            if hasattr(self, "soe_box"):
                self.log_soe(line)

        if self.running:
            self.after(50, self._drain_protocol_errors)

    def _init_udp_cmd_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(0.25)
            sock.bind((UDP_BRIDGE_HOST, UDP_PY_CMD_PORT))
            self._udp_rx_sock = sock
        except OSError as exc:
            self.mms_last_error = f"Falha ao abrir porta UDP {UDP_PY_CMD_PORT}: {exc}"
            try:
                sock.close()
            except OSError:
                pass
            self._udp_rx_sock = None

    def _udp_state_snapshot(self):
        with self.state_lock:
            return {
                "52L1": 2 if self.bay_status["52L1"]["closed"] else 1,
                "52L2": 2 if self.bay_status["52L2"]["closed"] else 1,
                "89BP": 1 if self.bay_status["89BP"]["closed"] else 0,
                "89T1": 1 if self.bay_status["89T1"]["closed"] else 0,
                "81U": 1 if self.prot_81["81U_tripped"] else 0,
                "81O": 1 if self.prot_81["81O_tripped"] else 0,
                "hz": round(float(self.freq_hz), 3),
                "kv": round(float(self.transf_status["voltage"]), 3),
                "amp": round(float(self.transf_status["current"]), 3),
            }

    def send_udp_state_to_c(self):
        try:
            raw = (json.dumps(self._udp_state_snapshot(), separators=(",", ":")) + "\n").encode("utf-8")
            self._udp_tx_sock.sendto(raw, (UDP_BRIDGE_HOST, UDP_C_SERVER_PORT))
        except OSError:
            pass

    def _send_udp_operate_ack(self, seq: int, accepted: bool, reason: str = ""):
        payload = self._udp_state_snapshot()
        payload.update({
            "ack": bool(accepted),
            "ok": bool(accepted),
            "status": "accepted" if accepted else "rejected",
            "seq": int(seq),
        })
        if reason:
            payload["reason"] = str(reason)
        try:
            raw = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            self._udp_tx_sock.sendto(raw, (UDP_BRIDGE_HOST, UDP_C_SERVER_PORT))
            return True
        except OSError as exc:
            self._report_protocol_error("UDP-ACK", exc)
            return False

    def _log_remote_operate_rejected(self, bay_id: str, reason: str):
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{ts}] [MMS/UDP] COMANDO {bay_id} REJEITADO PELO CILO: {reason}\n"
        self.log_alarm(msg)
        self.log_soe(msg)
        if hasattr(self, "lbl_cilo_feedback"):
            self.lbl_cilo_feedback.configure(text=f"BLOQUEIO CILO ({bay_id}): {reason}", text_color="#ff5252")

    def _finish_remote_operate_ui(self, bay_id: str, close_target: bool):
        status_str = "FECHADO" if close_target else "ABERTO"
        self.draw_mimic_diagram()
        self.update_control_buttons_visual()
        self.refresh_nodes_tree()
        if bay_id in ("89BP", "89T1"):
            self._publish_switch_goose()
            object_ref = "XSWI1_BP" if bay_id == "89BP" else "XSWI2_T1"
        else:
            self.enviar_pacote_goose(evento=f"POS_{bay_id}_MMS", status=status_str)
            object_ref = "XCBR1" if bay_id == "52L1" else "XCBR2"
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{ts}] [MMS/UDP] Comando remoto {object_ref}.Pos -> {bay_id} {status_str}.\n"
        self.log_alarm(msg)
        self.log_soe(msg)

    def _apply_remote_operate(self, bay_id: str, close_target: bool, seq: int):
        if not self.running:
            return

        with self.state_lock:
            allowed, reason = self._check_cilo_interlock(bay_id, close_target)
            if allowed:
                self.bay_status[bay_id]["closed"] = close_target
                if bay_id in ("52L1", "52L2"):
                    for pole in self.bay_status[bay_id]["poles"]:
                        self.bay_status[bay_id]["poles"][pole] = close_target
                    self.bay_status[bay_id]["discrepancy"] = False
                self._recalc_electrical_state()

        self._send_udp_operate_ack(seq, allowed, reason if not allowed else "")
        if not allowed:
            self._ui_call(self._log_remote_operate_rejected, bay_id, reason)
            return

        self._ui_call(self._finish_remote_operate_ui, bay_id, close_target)

    def on_goose_event(self, payload):
        """Enfileira cada GOOSE recebido para aplicação ordenada na GUI."""
        if not self.running:
            return
        self._pending_goose_events.put(payload)

    @staticmethod
    def _parse_bool_or_dbpos(raw_val):
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, (int, float)):
            if int(raw_val) == 2:
                return True
            if int(raw_val) == 1:
                return False
            return bool(raw_val)
        if isinstance(raw_val, str):
            low = raw_val.strip().lower()
            if low in ("on", "true", "closed", "fechado", "2", "dbpos(2)"):
                return True
            if low in ("off", "false", "open", "aberto", "1", "dbpos(1)"):
                return False
        return None

    def _apply_goose_subscriber_event(self, payload):
        """Interpreta o dataset GOOSE dsBay e atualiza os nove sinais no SCADA."""
        if not self.running:
            return

        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]

        if not isinstance(payload, dict):
            self.log_soe(f"[{ts}] [GOOSE-SUB] {payload}\\n")
            return

        go_id = str(payload.get("goID", ""))

        gocb_ref = str(payload.get("gocbRef", ""))
        st_num = payload.get("stNum", "?")
        sq_num = payload.get("sqNum", "?")

        # Os GOOSE dedicados dos seccionadores são tratados separadamente do dsBay.
        # Dbpos é ENUM: 0=intermediate, 1=off/open, 2=on/closed, 3=bad-state.
        dedicated_switch = None
        if gocb_ref.endswith("$GO$gcb89BP") or go_id.upper() in ("POS_89BP", "89BP"):
            dedicated_switch = "89BP"
        elif gocb_ref.endswith("$GO$gcb89T1") or go_id.upper() in ("POS_89T1", "89T1"):
            dedicated_switch = "89T1"

        if dedicated_switch is not None:
            event_key = gocb_ref or go_id or dedicated_switch
            previous_st_num = self._last_goose_st_num.get(event_key)
            if previous_st_num == st_num:
                return

            structured = payload.get("valuesStructured")
            if not isinstance(structured, list) or len(structured) != 1 or not isinstance(structured[0], dict):
                self.log_soe(
                    f"[{ts}] [GOOSE-SUB] ERRO: {dedicated_switch} requer exatamente 1 membro estruturado. Evento descartado.\n"
                )
                return

            member = structured[0]
            data_type = str(member.get("dataType", member.get("type", ""))).strip().lower()
            if data_type and data_type not in ("bit string", "integer", "unsigned", "enum", "dbpos", "bitstring"):
                self.log_soe(
                    f"[{ts}] [GOOSE-SUB] ERRO: tipo Dbpos inesperado em {dedicated_switch}: {data_type!r}.\n"
                )
                return

            raw_value = member.get("value", member.get("val", member.get("state")))
            if isinstance(raw_value, bool):
                closed = None
            elif isinstance(raw_value, (int, float)):
                numeric = int(raw_value)
                closed = (numeric == 2) if float(raw_value) == numeric and numeric in (1, 2) else None
            elif isinstance(raw_value, str):
                normalized = raw_value.strip().lower().replace(" ", "")
                dbpos_map = {
                    # TShark pode expor o bitstring Dbpos como octeto hexadecimal:
                    # 0x80 = 10 (ON/fechado); 0x40 = 01 (OFF/aberto).
                    "80": True, "0x80": True, "40": False, "0x40": False,
                    "10": True, "01": False, "2": True, "1": False,
                    "dbpos(2)": True, "dbpos(1)": False,
                    "on": True, "closed": True, "fechado": True,
                    "off": False, "open": False, "aberto": False,
                }
                closed = dbpos_map.get(normalized)
            else:
                closed = None

            if closed is None:
                self.log_soe(
                    f"[{ts}] [GOOSE-SUB] ERRO: Dbpos inválido em {dedicated_switch}: {raw_value!r}. Evento descartado.\n"
                )
                return

            self._last_goose_st_num[event_key] = st_num
            state_changed = False
            with self.state_lock:
                item = self.bay_status[dedicated_switch]
                if item["closed"] != closed:
                    item["closed"] = closed
                    for pole in item["poles"]:
                        item["poles"][pole] = closed
                    item["discrepancy"] = False
                    state_changed = True
                self._recalc_electrical_state()

            self.log_soe(
                f"[{ts}] [GOOSE-SUB] {dedicated_switch} decodificado: "
                f"{'FECHADO' if closed else 'ABERTO'} (Dbpos={raw_value!r}, StNum={st_num}).\n"
            )
            if state_changed:
                self.draw_mimic_diagram()
                self.update_control_buttons_visual()
                self.refresh_nodes_tree()
                self.send_udp_state_to_c()
            return

        # O dataset agregado dsBay é identificado pelo goID ou pelo GoCBRef.
        is_dsbay = (
            go_id == "DS_BAY_230KV"
            or gocb_ref.endswith("$GO$gcb01")
        )
        if not is_dsbay:
            return

        # SqNum cresce nas retransmissões; novo StNum indica mudança de estado.
        event_key = gocb_ref or go_id or "dsBay"
        previous_st_num = self._last_goose_st_num.get(event_key)
        if previous_st_num == st_num:
            return

        self.log_soe(
            f"[{ts}] [GOOSE-SUB] goID={go_id} "
            f"stNum={st_num} sqNum={sq_num}\n"
        )

        structured = payload.get("valuesStructured")
        if not isinstance(structured, list) or len(structured) != 9:
            received = len(structured) if isinstance(structured, list) else 0
            self.log_soe(
                f"[{ts}] [GOOSE-SUB] ERRO: dsBay requer 9 membros; "
                f"recebidos={received}. Evento descartado.\\n"
            )
            return

        try:
            expected_types = (
                ("Bit String", "Integer", "Unsigned", "Enum"),
                ("Bit String", "Integer", "Unsigned", "Enum"),
                ("Bit String", "Integer", "Unsigned", "Enum"),
                ("Bit String", "Integer", "Unsigned", "Enum"),
                ("Floating Point",), ("Floating Point",), ("Floating Point",),
                ("Boolean",), ("Boolean",),
            )
            for index, allowed in enumerate(expected_types):
                actual = structured[index].get("dataType")
                if actual not in allowed:
                    raise ValueError(
                        f"membro {index + 1}: tipo {actual!r}; esperado um de {allowed!r}"
                    )

            raw = [item.get("value") for item in structured]

            # IEC 61850 Dbpos: 10/2 = ON (fechado); 01/1 = OFF (aberto).
            # Algumas implementações entregam o valor enumerado como inteiro,
            # outras como texto binário de dois bits.
            states = []
            for index in range(4):
                value = raw[index]
                if isinstance(value, bool):
                    raise ValueError(
                        f"Dbpos inválido no membro {index + 1}: Boolean não é Dbpos"
                    )
                if isinstance(value, (int, float)):
                    numeric = int(value)
                    if float(value) != numeric or numeric not in (1, 2):
                        raise ValueError(
                            f"Dbpos inválido no membro {index + 1}: {value!r}"
                        )
                    states.append(numeric == 2)
                    continue

                if isinstance(value, str):
                    normalized = value.strip().lower().replace(" ", "")
                    dbpos_map = {
                        # Representação de bitstring do TShark: 0x80=10, 0x40=01.
                        "80": True, "0x80": True, "40": False, "0x40": False,
                        "10": True, "01": False,
                        "2": True, "1": False,
                        "dbpos(2)": True, "dbpos(1)": False,
                        "on": True, "closed": True, "fechado": True,
                        "off": False, "open": False, "aberto": False,
                    }
                    if normalized in dbpos_map:
                        states.append(dbpos_map[normalized])
                        continue

                raise ValueError(
                    f"Dbpos inválido no membro {index + 1}: {value!r}"
                )

            frequency = float(raw[4])
            voltage = float(raw[5])
            current = float(raw[6])

            if not all(math.isfinite(value) for value in (frequency, voltage, current)):
                raise ValueError("frequência, tensão ou corrente não finita")
            if frequency <= 0 or voltage < 0 or current < 0:
                raise ValueError("frequência, tensão ou corrente fora da faixa válida")

            underfrequency_trip = raw[7]
            overfrequency_trip = raw[8]
            if not isinstance(underfrequency_trip, bool):
                raise ValueError("PTUF1.Op.general não foi decodificado como Boolean")
            if not isinstance(overfrequency_trip, bool):
                raise ValueError("PTOF1.Op.general não foi decodificado como Boolean")

        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            self.log_soe(
                f"[{ts}] [GOOSE-SUB] ERRO ao interpretar dsBay: {exc}. "
                f"Evento descartado.\\n"
            )
            return

        self._last_goose_st_num[event_key] = st_num
        state_changed = False
        equipment = ("52L1", "52L2", "89BP", "89T1")

        with self.state_lock:
            for name, closed in zip(equipment, states):
                item = self.bay_status[name]
                if item["closed"] != closed:
                    item["closed"] = closed
                    for pole in item["poles"]:
                        item["poles"][pole] = closed
                    item["discrepancy"] = False
                    state_changed = True

            if self.freq_hz != frequency:
                self.freq_hz = frequency
                state_changed = True

            if self.transf_status["voltage"] != voltage:
                self.transf_status["voltage"] = voltage
                state_changed = True

            if self.transf_status["current"] != current:
                self.transf_status["current"] = current
                state_changed = True

            if self.prot_81["81U_tripped"] != underfrequency_trip:
                self.prot_81["81U_tripped"] = underfrequency_trip
                state_changed = True

            if self.prot_81["81O_tripped"] != overfrequency_trip:
                self.prot_81["81O_tripped"] = overfrequency_trip
                state_changed = True

            # Atualiza correntes por equipamento e coerência elétrica do bay.
            self._recalc_electrical_state()

        self.log_soe(
            f"[{ts}] [GOOSE-SUB] dsBay decodificado: "
            f"52L1={'FECHADO' if states[0] else 'ABERTO'} | "
            f"52L2={'FECHADO' if states[1] else 'ABERTO'} | "
            f"89BP={'FECHADA' if states[2] else 'ABERTA'} | "
            f"89T1={'FECHADA' if states[3] else 'ABERTA'} | "
            f"F={frequency:.3f} Hz | V={voltage:.3f} kV | "
            f"I={current:.3f} A | "
            f"81U={'ATUADA' if underfrequency_trip else 'NORMAL'} | "
            f"81O={'ATUADA' if overfrequency_trip else 'NORMAL'}\\n"
        )

        if state_changed:
            self.draw_mimic_diagram()
            self.update_control_buttons_visual()
            self.refresh_nodes_tree()
            self.send_udp_state_to_c()

    def _loop_udp_commands(self):
        while self.running:
            sock = self._udp_rx_sock
            if sock is None:
                time.sleep(0.5)
                continue
            try:
                data, _ = sock.recvfrom(2048)
                if not data:
                    continue
                for raw_line in data.decode("utf-8", errors="ignore").splitlines():
                    line = raw_line.strip()
                    if not line:
                        continue
                    msg = json.loads(line)
                    if msg.get("cmd") == "OPERATE" and msg.get("bay") in ("52L1", "52L2", "89BP", "89T1"):
                        bay_id = msg.get("bay")
                        raw_close = msg.get("close", msg.get("ctlVal", 1) == 2)
                        if isinstance(raw_close, bool):
                            close_target = raw_close
                        elif isinstance(raw_close, (int, float)):
                            close_target = int(raw_close) == 2
                        elif isinstance(raw_close, str):
                            close_target = raw_close.strip().lower() in ("true", "1", "2", "close", "closed", "fechado")
                        else:
                            raise ValueError(f"Valor de comando OPERATE inválido: {raw_close!r}")
                        seq = int(msg.get("seq", 0))
                        if seq <= 0 or seq > 0xFFFFFFFF:
                            raise ValueError(f"Sequência OPERATE inválida: {seq}")
                        self._apply_remote_operate(bay_id, close_target, seq)
            except socket.timeout:
                continue
            except Exception as exc:
                if self.running:
                    self._report_protocol_error("UDP", exc)
                time.sleep(0.1)

    def on_close(self):
        self.running = False
        self.sv_running = False
        self.stop_dsbay_goose_publisher()
        if self.goose_subscriber is not None:
            for method_name in ("stop", "shutdown"):
                fn = getattr(self.goose_subscriber, method_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    break
        try:
            if self._udp_rx_sock is not None:
                self._udp_rx_sock.close()
        except OSError:
            pass
        try:
            self._udp_tx_sock.close()
        except OSError:
            pass
        self.stop_mms_server()
        self.destroy()

    def discover_network_adapters(self):
        """Consulta interfaces e IPv4 via Base64 UTF-8 sem alterar a configuração do Windows."""
        adapters = []
        if os.name == "nt":
            ps_script = r"""
$ErrorActionPreference = 'Stop'
$result = @(
    Get-NetAdapter -IncludeHidden | ForEach-Object {
        $adapter = $_
        $addresses = @(
            Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object {
                $_.IPAddress -ne '0.0.0.0' -and
                $_.IPAddress -notlike '127.*' -and
                $_.IPAddress -notlike '169.254.*'
            } |
            Select-Object -ExpandProperty IPAddress
        )
        [pscustomobject]@{
            Name = [string]$adapter.Name
            Description = [string]$adapter.InterfaceDescription
            Status = [string]$adapter.Status
            MacAddress = [string]$adapter.MacAddress
            IPv4 = @($addresses)
        }
    }
)
$jsonText = ConvertTo-Json -InputObject $result -Depth 4 -Compress
[Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($jsonText))
"""
            try:
                result = subprocess.run(
                    ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    encoding="ascii",
                    errors="ignore",
                    timeout=12,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    check=False,
                )
                b64_out = "".join((result.stdout or "").split())
                if result.returncode == 0 and b64_out:
                    decoded_json = base64.b64decode(b64_out).decode("utf-8", errors="replace")
                    data = json.loads(decoded_json)
                    if isinstance(data, dict):
                        data = [data]
                    for item in data or []:
                        ips = item.get("IPv4") or []
                        if isinstance(ips, str):
                            ips = [ips]
                        clean_ips = []
                        for value in ips:
                            try:
                                parsed = ipaddress.IPv4Address(str(value).strip())
                                if parsed.is_global or (not parsed.is_loopback and not parsed.is_link_local and not parsed.is_unspecified and not parsed.is_multicast):
                                    clean_ips.append(str(parsed))
                            except ipaddress.AddressValueError:
                                continue
                        name = _clean_text(item.get("Name"))
                        if name:
                            adapters.append({
                                "name": name,
                                "description": _clean_text(item.get("Description")),
                                "status": _clean_text(item.get("Status")),
                                "mac": _clean_text(item.get("MacAddress")),
                                "ipv4": list(dict.fromkeys(clean_ips)),
                            })
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
                adapters = []

        if SCAPY_AVAILABLE:
            for rec in _iter_scapy_iface_records():
                dev = _clean_text(rec.get("dev"))
                desc = _clean_text(rec.get("description") or dev)
                ip = _clean_text(rec.get("ip"))
                mac = _clean_text(rec.get("mac")).replace("-", ":").lower()
                desc_low = desc.casefold()
                is_wifi = any(token in desc_low for token in ("wi-fi", "wifi", "wireless", "wlan", "802.11"))
                clean_ip = []
                try:
                    parsed = ipaddress.IPv4Address(ip)
                    if not parsed.is_loopback and not parsed.is_link_local and not parsed.is_unspecified and not parsed.is_multicast:
                        clean_ip = [str(parsed)]
                except ipaddress.AddressValueError:
                    pass

                matched = None
                for item in adapters:
                    item_mac = _clean_text(item.get("mac")).replace("-", ":").lower()
                    item_desc = _clean_text(item.get("description")).casefold()
                    item_name = _clean_text(item.get("name")).casefold()
                    if (mac and item_mac and mac == item_mac) or desc_low in (item_desc, item_name):
                        matched = item
                        break
                    if is_wifi and any(token in (item_desc + " " + item_name) for token in ("wi-fi", "wifi", "wireless", "wlan", "802.11")):
                        matched = item
                        break

                if matched is not None:
                    matched["scapy_dev"] = dev
                    if clean_ip:
                        matched["ipv4"] = list(dict.fromkeys(matched.get("ipv4", []) + clean_ip))
                    if mac and not matched.get("mac"):
                        matched["mac"] = mac
                    continue

                adapters.append({
                    "name": "Wi-Fi" if is_wifi else (desc or dev),
                    "description": desc or dev,
                    "status": "Detectada pelo Npcap",
                    "mac": mac,
                    "ipv4": clean_ip,
                    "scapy_dev": dev,
                })

        consolidated = {}
        for item in adapters:
            name = _clean_text(item.get("name"))
            if not name:
                continue
            key = name.casefold()
            if key not in consolidated:
                consolidated[key] = item
            else:
                existing = consolidated[key]
                existing["ipv4"] = list(dict.fromkeys(existing.get("ipv4", []) + item.get("ipv4", [])))
                if item.get("scapy_dev"):
                    existing["scapy_dev"] = item["scapy_dev"]
                if not existing.get("mac") and item.get("mac"):
                    existing["mac"] = item["mac"]
        return list(consolidated.values())

    def _adapter_for_name(self, iface_name):
        name = _clean_text(iface_name).lower()
        return next((item for item in self.network_adapters if item.get("name", "").lower() == name), None)

    def _get_windows_ipv4_map(self):
        return [ip for item in self.network_adapters for ip in item.get("ipv4", [])]

    def resolve_interface_ipv4(self, iface_name):
        adapter = self._adapter_for_name(iface_name)
        if adapter and adapter.get("ipv4"):
            return adapter["ipv4"][0]
        if SCAPY_AVAILABLE and iface_name:
            try:
                iface_real = _resolve_scapy_iface(iface_name)
                if callable(get_if_addr):
                    ip_iface = get_if_addr(iface_real)
                    if ip_iface and ip_iface != "0.0.0.0" and not str(ip_iface).startswith("127."):
                        return str(ip_iface)
            except Exception:
                pass
        return ""

    def _validate_mms_bind_ip(self, iface_name, ip_text):
        try:
            ip = str(ipaddress.IPv4Address((ip_text or "").strip()))
        except ipaddress.AddressValueError:
            raise ValueError("Informe um endereço IPv4 válido.")
        ip_obj = ipaddress.IPv4Address(ip)
        if ip_obj.is_unspecified or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_reserved:
            raise ValueError("Use um endereço IPv4 unicast válido atribuído à interface selecionada.")
        adapter = self._adapter_for_name(iface_name)
        if not adapter:
            self.network_adapters = self.discover_network_adapters()
            adapter = self._adapter_for_name(iface_name)
        if not adapter:
            raise ValueError("A interface selecionada não foi encontrada. Atualize a lista de placas.")
        assigned = adapter.get("ipv4", [])
        if ip not in assigned:
            self.network_adapters = self.discover_network_adapters()
            adapter = self._adapter_for_name(iface_name)
            assigned = adapter.get("ipv4", []) if adapter else []
        if ip not in assigned:
            raise ValueError(f"O endereço {ip} não está atribuído à interface '{iface_name}'. IPv4 encontrados: {', '.join(assigned) or 'nenhum'}.")
        return ip

    def refresh_network_adapters(self):
        current = _clean_text(self.interface_selecionada.get())
        self.network_adapters = self.discover_network_adapters()
        names = [item["name"] for item in self.network_adapters] or ["Nenhuma interface encontrada"]
        self.lista_interfaces = names
        self.menu_iface.configure(values=names)
        if current not in names:
            current = next((item["name"] for item in self.network_adapters if item.get("ipv4")), names[0])
            self.interface_selecionada.set(current)
        self._selected_iface_name = current
        current_ip = self.mms_ip_entry_value.get().strip()
        adapter = self._adapter_for_name(current)
        if not adapter or current_ip not in adapter.get("ipv4", []):
            self.mms_ip_entry_value.set(self.resolve_interface_ipv4(current))
        self.update_mms_badge()

    def export_current_scl(self, ask_dialog=False):
        if not SCL_EXPORT_AVAILABLE or export_scl_icd is None:
            msg = f"[SCL] Exportador indisponível: {SCL_EXPORT_IMPORT_ERROR or 'scl_export.py não encontrado'}."
            self.log_alarm(msg + "\n")
            return None

        iface = _clean_text(self.interface_selecionada.get() if hasattr(self, "interface_selecionada") else "")
        ip_val = _clean_text(self.mms_ip_entry_value.get() if hasattr(self, "mms_ip_entry_value") else "")
        if not ip_val:
            ip_val = self.resolve_interface_ipv4(iface) or "127.0.0.1"

        with self.mms_lock:
            port_val = self.mms_port_active or 102
            if self.mms_running and self.mms_bind_ip:
                ip_val = self.mms_bind_ip

        subscriber_exe = ""
        if callable(resolve_goose_subscriber_exe_path):
            try:
                subscriber_exe = resolve_goose_subscriber_exe_path() or ""
            except Exception:
                subscriber_exe = ""

        if subscriber_exe and os.path.isfile(subscriber_exe):
            base_dir = os.path.dirname(os.path.abspath(subscriber_exe))
        else:
            base_dir = (
                os.path.dirname(os.path.abspath(sys.executable))
                if getattr(sys, "frozen", False)
                else os.path.dirname(os.path.abspath(__file__))
            )

        os.makedirs(base_dir, exist_ok=True)
        default_path = os.path.join(base_dir, "E230kV_Substation.icd")

        out_path = default_path
        if ask_dialog:
            try:
                out_path = filedialog.asksaveasfilename(
                    title="Salvar SCL/ICD",
                    defaultextension=".icd",
                    initialfile="E230kV_Substation.icd",
                    initialdir=base_dir,
                    filetypes=[("SCL/ICD", "*.icd"), ("Todos os arquivos", "*.*")],
                )
            except Exception:
                out_path = default_path
            if not out_path:
                self.log_soe("[SCL] Exportação cancelada pelo usuário.\n")
                return None

        try:
            saved_path = export_scl_icd(out_path, mms_ip=ip_val, mms_port=port_val)
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            line = f"[{ts}] [SCL] ICD exportado em '{saved_path}' (IP={ip_val}, Porta={port_val}, Placa={iface or 'auto'}).\n"
            self.log_soe(line)
            return saved_path
        except Exception as exc:
            err_line = f"[SCL] Falha ao exportar ICD: {exc}\n"
            self.log_alarm(err_line)
            return None

    def update_mms_badge(self):
        if not hasattr(self, "lbl_mms_status"):
            return

        iface = _clean_text(self.interface_selecionada.get()) or "N/A"
        ip_alvo = self.mms_ip_entry_value.get().strip() if hasattr(self, "mms_ip_entry_value") else self.resolve_interface_ipv4(iface)

        with self.mms_lock:
            mms_on = self.mms_running
            porta = self.mms_port_active
            bind_ip = self.mms_bind_ip
            err = self.mms_last_error
            restarting = self._restarting_mms

        if restarting:
            self.lbl_mms_status.configure(
                text=f"MMS: RECONECTANDO | {iface} ({ip_alvo})...",
                text_color="#ffd600",
                fg_color="#2b2612"
            )
        elif mms_on and porta and bind_ip:
            modo = "C-LIB" if (self._c_mms_proc is not None and self._c_mms_proc.poll() is None) else "ERRO"
            self.lbl_mms_status.configure(
                text=f"MMS ({modo}): ATIVO | {iface} ({bind_ip}:{porta})",
                text_color="#00e676",
                fg_color="#122b1d"
            )
        elif err:
            self.lbl_mms_status.configure(
                text=f"MMS: ERRO | {iface} ({ip_alvo}) — {err}",
                text_color="#ff5252",
                fg_color="#2e1518"
            )
        else:
            self.lbl_mms_status.configure(
                text=f"MMS: PARADO | {iface} ({ip_alvo})",
                text_color="#ffb74d",
                fg_color="#2b2112"
            )

    def on_interface_changed(self, nova_placa):
        placa_limpa = _clean_text(nova_placa)
        self.interface_selecionada.set(placa_limpa)
        self._selected_iface_name = placa_limpa
        ip_novo = self.resolve_interface_ipv4(placa_limpa)
        self.mms_ip_entry_value.set(ip_novo)

        with self.mms_lock:
            was_mms_on = self.mms_running
            if was_mms_on:
                self._restarting_mms = True

        if was_mms_on:
            self.update_mms_badge()
            threading.Thread(
                target=self._restart_mms_worker,
                args=(placa_limpa, ip_novo),
                daemon=True
            ).start()
        else:
            self.update_mms_badge()
            self.refresh_nodes_tree()
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            self.log_soe(f"[{ts}] [REDE] Placa alterada para '{placa_limpa}' (IPv4: {ip_novo}) | MMS: PARADO.\n")

    def apply_mms_network_settings(self):
        iface = _clean_text(self.interface_selecionada.get())
        try:
            bind_ip = self._validate_mms_bind_ip(iface, self.mms_ip_entry_value.get())
        except ValueError as exc:
            self.mms_last_error = str(exc)
            self.update_mms_badge()
            self.log_alarm(f"[REDE] Configuração MMS recusada: {exc}\n")
            return
        self._selected_iface_name = iface
        with self.mms_lock:
            was_on = self.mms_running
            if was_on:
                self._restarting_mms = True
        if was_on:
            self.update_mms_badge()
            threading.Thread(target=self._restart_mms_worker, args=(iface, bind_ip), daemon=True).start()
        else:
            threading.Thread(target=self.start_mms_server, kwargs={"preferred_ip": bind_ip}, daemon=True).start()

    def _restart_mms_worker(self, placa_limpa, ip_novo):
        try:
            self.stop_mms_server()
            self.start_mms_server(preferred_ip=ip_novo)
        finally:
            with self.mms_lock:
                self._restarting_mms = False
            if self.running:
                self._ui_call(self._after_interface_restart, placa_limpa, ip_novo)

    def _after_interface_restart(self, placa_limpa, ip_novo):
        self.update_mms_badge()
        self.refresh_nodes_tree()
        if hasattr(self, "btn_mms_toggle"):
            if self.mms_running:
                self.btn_mms_toggle.configure(text="MMS: ON", fg_color="#1b8a4b", hover_color="#146c3a")
            else:
                self.btn_mms_toggle.configure(text="MMS: OFF", fg_color="#37474f", hover_color="#455a64")
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        status_mms = f"{self.mms_bind_ip}:{self.mms_port_active}" if (self.mms_running and self.mms_port_active) else "PARADO"
        self.log_soe(f"[{ts}] [REDE] Placa alterada para '{placa_limpa}' (IPv4: {ip_novo}) | MMS: {status_mms}.\n")

    def create_header(self):
        header_frame = ctk.CTkFrame(self, height=96, corner_radius=0, fg_color=("#1f1f1f", "#141414"))
        header_frame.grid(row=0, column=0, sticky="ew")
        header_frame.grid_columnconfigure(4, weight=1)

        title_label = ctk.CTkLabel(header_frame, text="⚡ SUPERVISÓRIO SCADA 230kV — IEC 61850", font=ctk.CTkFont(size=15, weight="bold"))
        title_label.grid(row=0, column=0, padx=12, pady=10, sticky="w")

        iface_frame = ctk.CTkFrame(header_frame, fg_color="transparent")
        iface_frame.grid(row=0, column=1, padx=6, pady=5)

        lbl_iface = ctk.CTkLabel(iface_frame, text="Placa Rede:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#3498db")
        lbl_iface.pack(side="left", padx=2)

        self.menu_iface = ctk.CTkComboBox(
            iface_frame,
            values=self.lista_interfaces,
            variable=self.interface_selecionada,
            width=145,
            height=28,
            font=ctk.CTkFont(size=11),
            command=self.on_interface_changed
        )
        self.menu_iface.pack(side="left", padx=2)

        ctk.CTkLabel(iface_frame, text="IP MMS:", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left", padx=(8, 2))
        self.entry_mms_ip = ctk.CTkEntry(iface_frame, textvariable=self.mms_ip_entry_value, width=112, height=28, font=ctk.CTkFont(size=11))
        self.entry_mms_ip.pack(side="left", padx=2)
        self.btn_apply_network = ctk.CTkButton(iface_frame, text="Aplicar", width=62, height=28, font=ctk.CTkFont(size=11), command=self.apply_mms_network_settings)
        self.btn_apply_network.pack(side="left", padx=2)
        self.btn_refresh_network = ctk.CTkButton(iface_frame, text="↻", width=30, height=28, font=ctk.CTkFont(size=13), command=self.refresh_network_adapters)
        self.btn_refresh_network.pack(side="left", padx=2)

        self.lbl_mms_status = ctk.CTkLabel(
            header_frame,
            text="MMS: INICIANDO...",
            font=ctk.CTkFont(size=11, family="Consolas", weight="bold"),
            text_color="#00e676",
            fg_color="#122b1d",
            corner_radius=6,
            width=340,
            height=32,
            wraplength=320,
            anchor="w",
            justify="left",
            padx=10,
            pady=4
        )
        self.lbl_mms_status.grid(row=0, column=2, padx=6, pady=8, sticky="w")

        # Linha exclusiva para os comandos de protocolo e exportação SCL.
        # Os três botões compartilham o mesmo frame para permanecerem lado a lado.
        scl_frame = ctk.CTkFrame(header_frame, fg_color="transparent", height=36)
        scl_frame.grid(row=1, column=0, columnspan=5, padx=12, pady=(0, 8), sticky="ew")
        scl_frame.grid_propagate(False)


        self.btn_export_scl = ctk.CTkButton(
            scl_frame,
            text="Exportar SCL",
            width=130,
            height=28,
            fg_color="#1f4e78",
            hover_color="#163a5a",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=lambda: self.export_current_scl(ask_dialog=True),
        )
        self.btn_export_scl.pack(side="left", anchor="w", padx=(0, 6))

        self.btn_sv_toggle = ctk.CTkButton(
            scl_frame,
            text="SV: OFF",
            width=74,
            height=28,
            fg_color="#37474f",
            hover_color="#455a64",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.toggle_sv
        )
        self.btn_sv_toggle.pack(side="left", padx=3)

        self.btn_mms_toggle = ctk.CTkButton(
            scl_frame,
            text="MMS: ON",
            width=82,
            height=28,
            fg_color="#1b8a4b",
            hover_color="#146c3a",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.toggle_mms
        )
        self.btn_mms_toggle.pack(side="left", padx=3)

        status_txt = "ESTADO: NORMAL (GOOSE + MMS | Npcap)" if SCAPY_AVAILABLE else "ESTADO: NORMAL (Simulação + MMS)"
        self.status_box = ctk.CTkLabel(
            scl_frame,
            text=status_txt,
            text_color="#00ff00" if SCAPY_AVAILABLE else "#f39c12",
            font=ctk.CTkFont(size=11, weight="bold")
        )
        self.status_box.pack(side="right", anchor="e", padx=(8, 0))

    def create_tabview(self):
        self.tabview = ctk.CTkTabview(self, fg_color="#1a1a1a")
        self.tabview.grid(row=1, column=0, sticky="nsew", padx=10, pady=10)

        self.tab_mimic = self.tabview.add("Diagrama Unifilar")
        self.tab_control = self.tabview.add("Telecomando & Inter-Bays")
        self.tab_prot = self.tabview.add("Proteção ANSI & TR1")
        self.tab_alarms = self.tabview.add("Painel de Alarmes")
        self.tab_trends = self.tabview.add("Gráficos de Tendência Multi-Variável")
        self.tab_nodes = self.tabview.add("Nós IEC 61850")
        self.tab_soe = self.tabview.add("Logger SOE")
        self.tab_goose_subscriber = self.tabview.add("GOOSE Subscriber")

        self.build_mimic_tab()
        self.build_control_tab()
        self.build_protection_tab()
        self.build_alarms_tab()
        self.build_trends_tab()
        self.build_nodes_tab()
        self.build_soe_tab()
        if GooseSubscriberModule is not None:
            try:
                self.goose_subscriber = GooseSubscriberModule(
                    parent=self.tab_goose_subscriber,
                    udp_host="0.0.0.0",
                    udp_port=50104,
                    on_event=self.on_goose_event,
                    on_log=lambda line: self._ui_call(self.log_soe, f"{line}\n"),
                )
                if getattr(self, 'goose_subscriber', None) is not None:
                    self.goose_subscriber.app = self
                self.goose_subscriber.build_tab(self.tab_goose_subscriber)
            except Exception as exc:
                self.goose_subscriber = None
                self.goose_subscriber_import_error = f"{type(exc).__name__}: {exc}"
        if self.goose_subscriber is None:
            ctk.CTkLabel(
                self.tab_goose_subscriber,
                text=f"GOOSE Subscriber indisponível: {self.goose_subscriber_import_error or 'módulo não carregado'}.\nVerifique se goose_subscriber_bridge.py está na pasta do SCADA.",
                text_color="#ffb74d",
                justify="left",
            ).pack(padx=20, pady=20, anchor="w")

    # =========================================================================
    # TOPOLOGIA DO UNIFILAR (MIMIC DIAGRAM) & INTERTRAVAMENTOS (CILO)
    # =========================================================================
    def is_transfer_bus_energized(self):
        return bool(self.bay_status["52L2"]["closed"] and not self.bay_status["52L2"]["discrepancy"])

    def is_bay_energized(self):
        b1_ok = self.bay_status["52L1"]["closed"] and not self.bay_status["52L1"]["discrepancy"]
        b2_ok = self.is_transfer_bus_energized()
        bp_ok = self.bay_status["89BP"]["closed"] and not self.bay_status["89BP"]["discrepancy"]
        # O bay/TR1 só pode receber tensão quando a fonte principal estiver ligada.
        return bool(self.main_bus_energized and (b1_ok or (bp_ok and b2_ok)))

    def has_any_voltage_reference(self):
        return bool(self.is_bay_energized() or self.is_transfer_bus_energized())

    def _check_ansi25_sync(self):
        """Avalia o permissivo ANSI 25 antes de colocar 52L1 e 52L2 em paralelo."""
        line_v = float(self.sync_check["line_voltage_kv"])
        transfer_v = float(self.sync_check["transfer_voltage_kv"])
        line_f = float(self.freq_hz)
        transfer_f = float(self.sync_check["transfer_frequency_hz"])
        line_phase = float(self.sync_check["line_phase_deg"])
        transfer_phase = float(self.sync_check["transfer_phase_deg"])

        if line_v <= 0.0 or transfer_v <= 0.0:
            return False, "ANSI 25: tensão de uma das fontes ausente."
        if line_f <= 0.0 or transfer_f <= 0.0:
            return False, "ANSI 25: frequência de uma das fontes inválida."

        delta_v_pct = abs(line_v - transfer_v) / max(line_v, transfer_v) * 100.0
        delta_f_hz = abs(line_f - transfer_f)
        delta_angle = abs((line_phase - transfer_phase + 180.0) % 360.0 - 180.0)

        failures = []
        if delta_v_pct > ANSI25_MAX_DELTA_V_PCT:
            failures.append(f"ΔV={delta_v_pct:.1f}% (limite {ANSI25_MAX_DELTA_V_PCT:.1f}%)")
        if delta_f_hz > ANSI25_MAX_DELTA_F_HZ:
            failures.append(f"Δf={delta_f_hz:.3f}Hz (limite {ANSI25_MAX_DELTA_F_HZ:.2f}Hz)")
        if delta_angle > ANSI25_MAX_DELTA_ANGLE_DEG:
            failures.append(f"Δφ={delta_angle:.1f}° (limite {ANSI25_MAX_DELTA_ANGLE_DEG:.1f}°)")

        if failures:
            return False, "ANSI 25 sem permissivo: " + "; ".join(failures) + "."
        return True, ""

    def _check_cilo_interlock(self, bay_id, should_close):
        b1 = self.bay_status["52L1"]
        b2 = self.bay_status["52L2"]
        bp = self.bay_status["89BP"]
        t1 = self.bay_status["89T1"]

        if should_close and bay_id in ("52L1", "52L2"):
            other_breaker = "52L2" if bay_id == "52L1" else "52L1"
            if self.bay_status[other_breaker]["closed"]:
                sync_ok, sync_reason = self._check_ansi25_sync()
                if not sync_ok:
                    return False, sync_reason

        if bay_id == "52L1" and b1["discrepancy"] and should_close:
            return False, "Disjuntor 52L1 em discrepância de polos: abra e inspecione antes de fechar."

        if should_close:
            if bay_id == "89T1":
                if b1["closed"] or b2["closed"] or bp["closed"]:
                    return False, "Chaves/disjuntores do bay fechados (52L1/52L2/89BP): abra antes de fechar a terra 89T1."
                if self.has_any_voltage_reference():
                    return False, "Bay ou barramento de transferência energizado: bloqueio de fechamento da Seccionadora Terra (89T1)."

            elif bay_id == "52L2":
                if t1["closed"]:
                    return False, "Seccionadora Terra (89T1) fechada: bloqueio de fechamento do Disjuntor 52L2."

            elif bay_id == "52L1":
                if t1["closed"]:
                    return False, "Seccionadora Terra (89T1) fechada: bloqueio de fechamento do Disjuntor 52L1."

            elif bay_id == "89BP":
                if t1["closed"]:
                    return False, "Seccionadora Terra (89T1) fechada: bloqueio de fechamento do Bypass (89BP)."
                if b1["closed"]:
                    return False, "Disjuntor 52L1 fechado: bloqueio de fechamento da 89BP."
                if self.is_transfer_bus_energized():
                    return False, "Barramento de transferência energizado: bloqueio de fechamento da 89BP."

        else:
            if bay_id in ("52L1", "52L2"):
                return True, ""

            if bay_id == "89BP":
                if bp["closed"] and b2["closed"] and float(self.transf_status.get("current", 0.0)) > 0.0:
                    return False, "89BP em condução com 52L2 fechado: bloqueio de abertura sob corrente."
                if bp["closed"] and b2["closed"] and not b1["closed"]:
                    return False, "89BP em condução pela transferência sem 52L1 fechado: feche 52L1 ou abra 52L2 antes de abrir 89BP."

            elif bay_id == "52L2":
                if bp["closed"] and not b1["closed"] and self.is_bay_energized():
                    return False, "Abertura de 52L2 sob carga de transferência sem 52L1 fechado: bloqueio CILO."

            elif bay_id == "52L1":
                if b1["closed"] and b2["closed"] and not bp["closed"]:
                    return False, "Abertura de 52L1 bloqueada: 52L2 fechado, mas o caminho de transferência pela 89BP não está estabelecido."
                if b1["closed"] and bp["closed"] and not b2["closed"]:
                    return False, "Abertura de 52L1 com 89BP fechado e 52L2 aberto: feche 52L2 antes de abrir 52L1."

        return True, ""

    def _recalc_electrical_state(self):
        energized = self.is_bay_energized()
        if energized:
            if self.transf_status["current"] <= 0.0:
                self.transf_status["current"] = 180.0
            if self.transf_status["voltage"] <= 0.0:
                self.transf_status["voltage"] = 230.0
        else:
            self.transf_status["current"] = 0.0
            self.transf_status["voltage"] = 0.0

        self.bay_status["52L1"]["current"] = self.transf_status["current"] if self.bay_status["52L1"]["closed"] else 0.0
        self.bay_status["52L2"]["current"] = self.transf_status["current"] if (self.bay_status["52L2"]["closed"] and self.bay_status["89BP"]["closed"]) else 0.0

    def _compute_electrical_measurements(self):
        with self.state_lock:
            main_bus_active = bool(self.main_bus_energized)
            bus_inf_active = self.is_bay_energized()
            tr_bar_active = self.is_transfer_bus_energized()
            tr_voltage = float(self.transf_status["voltage"]) if bus_inf_active else 0.0
            tr_current = float(self.transf_status["current"]) if bus_inf_active else 0.0
            tr_tap = int(self.transf_status["tap"])
            tr_temp = float(self.transf_status["temp"])
            tr_latency = float(self.transf_status["latency"])
            rated_mva = float(self.transf_status.get("rated_mva", 150.0))
            sec_kv = float(self.transf_status.get("secondary_kv", 13.8))
            freq_val = float(self.freq_hz)
            b1_closed = bool(self.bay_status["52L1"]["closed"])
            b1_disc = bool(self.bay_status["52L1"]["discrepancy"])
            b2_closed = bool(self.bay_status["52L2"]["closed"])
            bp_closed = bool(self.bay_status["89BP"]["closed"])
            b3_closed = bool(self.bay_status["89T1"]["closed"])
            any_81_trip = bool(self.prot_81["81U_tripped"] or self.prot_81["81O_tripped"])

        s_mva = (math.sqrt(3.0) * tr_voltage * tr_current) / 1000.0 if bus_inf_active else 0.0
        pf = 0.96 if bus_inf_active else 0.0
        p_mw = s_mva * pf
        q_mvar = math.sqrt(max(0.0, s_mva ** 2 - p_mw ** 2))
        sec_current_a = (s_mva * 1000.0) / (math.sqrt(3.0) * sec_kv) if (bus_inf_active and sec_kv > 0) else 0.0

        return {
            "main_bus_active": main_bus_active,
            "bus_active": bus_inf_active,
            "tr_bar_active": tr_bar_active,
            "voltage_kv": tr_voltage,
            "current_a": tr_current,
            "sec_current_a": sec_current_a,
            "freq_hz": freq_val,
            "p_mw": p_mw,
            "q_mvar": q_mvar,
            "s_mva": s_mva,
            "rated_mva": rated_mva,
            "tap": tr_tap,
            "temp_c": tr_temp,
            "latency_ms": tr_latency,
            "b1_closed": b1_closed,
            "b1_disc": b1_disc,
            "b2_closed": b2_closed,
            "bp_closed": bp_closed,
            "b3_closed": b3_closed,
            "any_81_trip": any_81_trip,
        }

    def build_mimic_tab(self):
        tab = self.tab_mimic
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)

        title = ctk.CTkLabel(
            tab,
            text="Mimic Diagram - Pátio 230kV (Simbologia SCADA: Disjuntores, Seccionadoras, TR1 e Medição)",
            font=ctk.CTkFont(size=14, weight="bold")
        )
        title.grid(row=0, column=0, pady=(8, 4))

        self.canvas_mimic = tk.Canvas(tab, bg="#000000", highlightthickness=0)
        self.canvas_mimic.grid(row=1, column=0, sticky="nsew", padx=10, pady=(4, 6))
        self.canvas_mimic.bind("<Configure>", lambda _e: self.draw_mimic_diagram())

        self._build_measurements_panel(tab)

        btn_frame = ctk.CTkFrame(tab, fg_color="transparent")
        btn_frame.grid(row=3, column=0, pady=(4, 8))

        ctk.CTkButton(btn_frame, text="Energizar Barra Principal", fg_color="#16803c", command=lambda: self.set_main_bus_energized(True)).pack(side="left", padx=5)
        ctk.CTkButton(btn_frame, text="Desenergizar Barra Principal", fg_color="#455a64", command=lambda: self.set_main_bus_energized(False)).pack(side="left", padx=5)
        ctk.CTkButton(btn_frame, text="Atualizar Desenho", fg_color="#2980b9", command=self.draw_mimic_diagram).pack(side="left", padx=5)
        ctk.CTkButton(btn_frame, text="Restabelecer Subestação", fg_color="#16a085", command=self.reset_patio).pack(side="left", padx=5)
        ctk.CTkButton(btn_frame, text="Simular Discrepância de Polos (52L1)", fg_color="#d35400", command=self.trigger_pole_discrepancy).pack(side="left", padx=5)

    def set_main_bus_energized(self, energized: bool):
        """Comando exclusivamente local da fonte simulada do barramento principal."""
        target = bool(energized)
        with self.state_lock:
            if self.main_bus_energized == target:
                return
            self.main_bus_energized = target
            self._recalc_electrical_state()

        # Atualização apenas da interface local: sem GOOSE, MMS, UDP ou telecomando.
        self.draw_mimic_diagram()
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        estado = "ENERGIZADA" if target else "DESENERGIZADA"
        self.log_soe(f"[{ts}] [BARRAMENTO PRINCIPAL] Fonte local {estado}. Sem publicação GOOSE ou manobra remota.\n")

    def _build_measurements_panel(self, parent):
        panel = ctk.CTkFrame(parent, fg_color="#0e131a", border_width=1, border_color="#2b3a4a", corner_radius=8)
        panel.grid(row=2, column=0, sticky="ew", padx=10, pady=(2, 4))
        for col in range(8):
            panel.grid_columnconfigure(col, weight=1)

        ctk.CTkLabel(
            panel,
            text="MEDIÇÃO ELÉTRICA TRIFÁSICA (MMXU1 / 230kV)",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color="#64b5f6"
        ).grid(row=0, column=0, columnspan=6, sticky="w", padx=10, pady=(5, 2))

        self.lbl_meas_bar_state = ctk.CTkLabel(
            panel,
            text="BAY: ENERGIZADO",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color="#00ff00"
        )
        self.lbl_meas_bar_state.grid(row=0, column=6, columnspan=2, sticky="e", padx=10, pady=(5, 2))

        cards_spec = [
            ("voltage", "TENSÃO 230kV", "0.00 kV", "#ffb74d"),
            ("current", "CORRENTE L1", "0.0 A", "#4fc3f7"),
            ("freq", "FREQUÊNCIA", "60.00 Hz", "#00e5ff"),
            ("mw", "POT. ATIVA", "0.00 MW", "#81c784"),
            ("mvar", "POT. REATIVA", "0.00 Mvar", "#ba68c8"),
            ("mva", "POT. APARENTE", "0.00 MVA", "#ffd54f"),
            ("sec_i", "SEC. 13.8kV", "0.0 A", "#fff176"),
            ("tap_temp", "TAP / TEMP", "TAP 6 | 65.5°C", "#a5d6a7"),
        ]

        self._meas_value_labels = {}
        for idx, (key, title_txt, init_txt, color_hex) in enumerate(cards_spec):
            card = ctk.CTkFrame(panel, fg_color="#151c26", corner_radius=6, border_width=1, border_color="#243242")
            card.grid(row=1, column=idx, sticky="ew", padx=4, pady=(2, 6))
            ctk.CTkLabel(
                card,
                text=title_txt,
                font=ctk.CTkFont(family="Consolas", size=9, weight="bold"),
                text_color="#90a4ae"
            ).pack(pady=(4, 0))
            val_lbl = ctk.CTkLabel(
                card,
                text=init_txt,
                font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
                text_color=color_hex
            )
            val_lbl.pack(pady=(1, 5))
            self._meas_value_labels[key] = val_lbl

    def refresh_measurements_panel(self):
        if not hasattr(self, "_meas_value_labels"):
            return
        m = self._compute_electrical_measurements()
        active = m["bus_active"]

        if m["b1_disc"]:
            self.lbl_meas_bar_state.configure(text="ALERTA: DISCREPÂNCIA 52L1", text_color="#ff5252")
        elif m["any_81_trip"]:
            self.lbl_meas_bar_state.configure(text="TRIP PROTEÇÃO ANSI 81", text_color="#ff5252")
        elif active:
            self.lbl_meas_bar_state.configure(text="BAY TR1: ENERGIZADO", text_color="#00ff00")
        else:
            self.lbl_meas_bar_state.configure(text="BAY TR1: DESENERGIZADO", text_color="#e53935")

        self._meas_value_labels["voltage"].configure(
            text=f"{m['voltage_kv']:.2f} kV",
            text_color="#ffb74d" if active else "#78909c"
        )
        self._meas_value_labels["current"].configure(
            text=f"{m['current_a']:.1f} A",
            text_color="#4fc3f7" if active else "#78909c"
        )
        hz_color = "#ff5252" if m["any_81_trip"] else ("#00e5ff" if m["freq_hz"] > 0 else "#78909c")
        self._meas_value_labels["freq"].configure(
            text=f"{m['freq_hz']:.2f} Hz",
            text_color=hz_color
        )
        self._meas_value_labels["mw"].configure(
            text=f"{m['p_mw']:.2f} MW",
            text_color="#81c784" if active else "#78909c"
        )
        self._meas_value_labels["mvar"].configure(
            text=f"{m['q_mvar']:.2f} Mvar",
            text_color="#ba68c8" if active else "#78909c"
        )
        self._meas_value_labels["mva"].configure(
            text=f"{m['s_mva']:.2f} MVA",
            text_color="#ffd54f" if active else "#78909c"
        )
        self._meas_value_labels["sec_i"].configure(
            text=f"{m['sec_current_a']:.1f} A",
            text_color="#fff176" if active else "#78909c"
        )
        self._meas_value_labels["tap_temp"].configure(
            text=f"TAP {m['tap']} | {m['temp_c']:.1f}°C",
            text_color="#a5d6a7" if active else "#ffb74d"
        )

    def _draw_breaker_52(self, c, cx, cy, size, is_closed, label, energized_green, discrepancy=False, is_energized=None):
        """Verde: fechado e energizado; cinza: fechado sem tensão; vermelho: aberto."""
        half = size / 2.0
        if discrepancy:
            fill_color = "#ff1744" if self.animation_toggle else "#c62828"
            outline_color = "#ffd600"
            txt_color = "#ffffff"
        elif is_closed:
            fill_color = energized_green if is_energized is not False else "#607d8b"
            outline_color = "#a5d6a7" if is_energized is not False else "#90a4ae"
            txt_color = "#000000"
        else:
            fill_color = "#d32f2f"
            outline_color = "#ff8a80"
            txt_color = "#ffffff"

        c.create_rectangle(cx - half, cy - half, cx + half, cy + half, fill=fill_color, outline=outline_color, width=2)
        c.create_text(cx, cy, text=label, fill=txt_color, font=("Consolas", 8, "bold"))

    def _draw_disconnector_89(self, c, x1, y1, x2, y2, is_closed, line_color, motorized=False, open_color="#c62828"):
        """Seccionadora tipo faca com terminais circulares vermelhos e lâmina articulada."""
        terminal_r = 3.2
        c.create_oval(x1 - terminal_r, y1 - terminal_r, x1 + terminal_r, y1 + terminal_r, fill="#e53935", outline="#ff8a80", width=1)
        c.create_oval(x2 - terminal_r, y2 - terminal_r, x2 + terminal_r, y2 + terminal_r, fill="#e53935", outline="#ff8a80", width=1)

        if is_closed:
            c.create_line(x1, y1, x2, y2, fill=line_color, width=3)
        else:
            dx = x2 - x1
            dy = y2 - y1
            if abs(dy) >= abs(dx):
                blade_x = x1 - abs(dy) * 0.48
                blade_y = y1 + dy * 0.88
            else:
                blade_x = x1 + dx * 0.88
                blade_y = y1 - abs(dx) * 0.48
            c.create_line(x1, y1, blade_x, blade_y, fill=open_color, width=3)

        if motorized:
            mx = (x1 + x2) / 2.0 - 13.0
            my = (y1 + y2) / 2.0
            c.create_text(mx, my, text="M", fill="#ffffff", font=("Consolas", 8, "bold"))

    def _draw_transformer_tr(self, c, cx, cy_top, cy_bot, r, color_top, color_bot, arrow_color):
        """Transformador com dois círculos sobrepostos e seta diagonal."""
        c.create_oval(cx - r, cy_top - r, cx + r, cy_top + r, outline=color_top, width=2.6)
        c.create_oval(cx - r, cy_bot - r, cx + r, cy_bot + r, outline=color_bot, width=2.6)
        c.create_line(
            cx - r * 1.15,
            cy_bot + r * 0.72,
            cx + r * 1.15,
            cy_top - r * 0.72,
            fill=arrow_color,
            width=2.2,
            arrow=tk.LAST
        )

    def draw_mimic_diagram(self):
        c = self.canvas_mimic
        c.delete("all")
        width = c.winfo_width()
        height = c.winfo_height()
        if width < 100:
            width = 900
        if height < 100:
            height = 460

        self.animation_toggle = not self.animation_toggle
        m = self._compute_electrical_measurements()

        b1_closed = m["b1_closed"]
        b2_closed = m["b2_closed"]
        bp_closed = m["bp_closed"]
        b3_closed = m["b3_closed"]
        b1_disc = m["b1_disc"]
        main_bus_active = m["main_bus_active"]
        transf_bar_active = m["tr_bar_active"]
        bus_inf_active = m["bus_active"]
        tr_voltage = m["voltage_kv"]
        tr_tap = m["tap"]
        tr_temp = m["temp_c"]
        tr_latency = m["latency_ms"]
        current_val = m["current_a"]
        freq_val = m["freq_hz"]
        p_mw = m["p_mw"]
        s_mva = m["s_mva"]
        rated_mva = m["rated_mva"]
        any_81_trip = m["any_81_trip"]

        energized_green = "#00e676"
        mv_color = "#ffd600"
        deenergized_color = "#455a64"

        main_bus_color = energized_green if main_bus_active else deenergized_color
        main_bus_status = "ENERGIZADO" if main_bus_active else "DESENERGIZADO"
        c.create_line(width * 0.10, height * 0.09, width * 0.90, height * 0.09, fill=main_bus_color, width=5)
        c.create_text(width * 0.50, height * 0.04, text=f"BARRAMENTO PRINCIPAL 230kV [{main_bus_status}]", fill=main_bus_color, font=("Consolas", 10, "bold"))

        transf_bar_color = energized_green if transf_bar_active else deenergized_color
        transf_bar_text_status = "ENERGIZADO" if transf_bar_active else "DESENERGIZADO"
        transf_bar_text_color = energized_green if transf_bar_active else "#ff5252"

        c.create_line(width * 0.10, height * 0.21, width * 0.90, height * 0.21, fill=transf_bar_color, width=3, dash=(6, 3))
        c.create_text(
            width * 0.50,
            height * 0.16,
            text=f"BARRAMENTO DE TRANSFERÊNCIA 230kV [{transf_bar_text_status}]",
            fill=transf_bar_text_color,
            font=("Consolas", 9, "bold")
        )

        b_size = max(30.0, min(42.0, min(width, height) * 0.078))
        half_b = b_size / 2.0
        cy_breakers = height * 0.34

        line1_energized = bool(main_bus_active and b1_closed and not b1_disc)
        line1_color = energized_green if line1_energized else deenergized_color
        line2_color = energized_green if b2_closed else deenergized_color

        c.create_line(width * 0.36, height * 0.09, width * 0.36, cy_breakers - half_b, fill=main_bus_color, width=3)
        c.create_line(width * 0.64, height * 0.21, width * 0.64, cy_breakers - half_b, fill=line2_color, width=3)

        self._draw_breaker_52(c, width * 0.36, cy_breakers, b_size, b1_closed, "52L1", energized_green, discrepancy=b1_disc, is_energized=line1_energized)
        self._draw_breaker_52(c, width * 0.64, cy_breakers, b_size, b2_closed, "52L2", energized_green, discrepancy=False)

        bp_x = width * 0.22
        bp_y1 = height * 0.21
        bp_y2 = cy_breakers
        bp_line_color = energized_green if (bp_closed and transf_bar_active) else deenergized_color
        c.create_line(width * 0.64, bp_y1, bp_x, bp_y1, fill=bp_line_color, width=2, dash=(4, 2))
        self._draw_disconnector_89(c, bp_x, bp_y1, bp_x, bp_y2, bp_closed, bp_line_color, motorized=True)
        c.create_line(bp_x, bp_y2, width * 0.36 - half_b, bp_y2, fill=bp_line_color, width=2, dash=(4, 2))
        c.create_text(
            bp_x - 36,
            (bp_y1 + bp_y2) * 0.5,
            text=f"89BP\n({'FECH.' if bp_closed else 'AB.'})",
            fill="#ffffff",
            font=("Consolas", 8, "bold")
        )

        bus_inf_y = height * 0.48
        c.create_line(width * 0.36, cy_breakers + half_b, width * 0.36, bus_inf_y, fill=line1_color, width=3)
        c.create_line(width * 0.64, cy_breakers + half_b, width * 0.64, bus_inf_y, fill=line2_color, width=3)

        bus_inf_color = energized_green if bus_inf_active else deenergized_color
        c.create_line(width * 0.36, bus_inf_y, width * 0.64, bus_inf_y, fill=bus_inf_color, width=3)

        tr_x = width * 0.48
        t1_y = height * 0.56
        t1_x1 = tr_x
        t1_x2 = tr_x + max(58.0, width * 0.085)

        r_tr = max(16.0, min(25.0, min(width, height) * 0.042))
        cy_tr_top = height * 0.69
        cy_tr_bot = cy_tr_top + r_tr * 1.35

        c.create_line(tr_x, bus_inf_y, tr_x, cy_tr_top - r_tr, fill=bus_inf_color, width=3)

        t1_line_color = "#ff5252" if b3_closed else deenergized_color
        self._draw_disconnector_89(c, t1_x1, t1_y, t1_x2, t1_y, b3_closed, t1_line_color, motorized=False)
        c.create_text(
            (t1_x1 + t1_x2) * 0.5 + 8,
            t1_y + 13,
            text=f"89T1 ({'TERRA' if b3_closed else 'AB.'})",
            fill="#ff5252" if b3_closed else "#ffffff",
            font=("Consolas", 8, "bold")
        )

        gnd_y = t1_y + 24
        c.create_line(t1_x2, t1_y, t1_x2, gnd_y, fill="#cfd8dc", width=2)
        c.create_line(t1_x2 - 12, gnd_y, t1_x2 + 12, gnd_y, fill="#cfd8dc", width=2.2)
        c.create_line(t1_x2 - 8, gnd_y + 5, t1_x2 + 8, gnd_y + 5, fill="#cfd8dc", width=1.8)
        c.create_line(t1_x2 - 4, gnd_y + 10, t1_x2 + 4, gnd_y + 10, fill="#cfd8dc", width=1.5)

        tr_color_top = energized_green if bus_inf_active else deenergized_color
        tr_color_bot = mv_color if bus_inf_active else deenergized_color
        tr_arrow_color = energized_green if bus_inf_active else deenergized_color
        tr_text_status = "ENERGIZADO" if bus_inf_active else "DESENERGIZADO"

        self._draw_transformer_tr(c, tr_x, cy_tr_top, cy_tr_bot, r_tr, tr_color_top, tr_color_bot, tr_arrow_color)
        c.create_line(tr_x, cy_tr_bot + r_tr, tr_x, height * 0.90, fill=tr_color_bot, width=3)
        c.create_text(tr_x - r_tr - 28, (cy_tr_top + cy_tr_bot) * 0.5 - 6, text="TR1", fill="#ffffff", font=("Consolas", 9, "bold"))
        c.create_text(tr_x - r_tr - 28, (cy_tr_top + cy_tr_bot) * 0.5 + 8, text=f"{rated_mva:.0f}MVA", fill="#90a4ae", font=("Consolas", 8))

        box_x1 = tr_x + r_tr + 18
        box_y1 = max(8.0, cy_tr_top - 16)
        box_x2 = box_x1 + 225
        box_y2 = box_y1 + 110
        c.create_rectangle(box_x1, box_y1, box_x2, box_y2, fill="#0d1117", outline="#455a64", width=1.5)

        rows_txt = [
            (f"V: {tr_voltage:6.2f} kV | I: {current_val:5.1f} A", energized_green if bus_inf_active else "#e53935", True),
            (f"P: {p_mw:6.2f} MW | S: {s_mva:5.2f} MVA", "#ffd600" if bus_inf_active else "#90a4ae", False),
            (f"F: {freq_val:6.2f} Hz | TAP {tr_tap:02d}", "#00e5ff" if freq_val > 0 else "#90a4ae", False),
            (f"TEMP: {tr_temp:4.1f} °C | {tr_text_status}", energized_green if bus_inf_active else "#e53935", True),
            (f"81U/81O: {'TRIP' if any_81_trip else 'OK'} | LAT: {tr_latency:4.1f} ms", "#ff5252" if any_81_trip else "#64b5f6", False),
        ]
        for idx, (txt, col, is_bold) in enumerate(rows_txt):
            yy = box_y1 + 11 + idx * 20
            if idx > 0:
                c.create_line(box_x1, yy - 9, box_x2, yy - 9, fill="#222d38", width=1)
            c.create_text(
                box_x1 + 8,
                yy,
                anchor="w",
                text=txt,
                fill=col,
                font=("Consolas", 8, "bold" if is_bold else "normal")
            )

        self.refresh_measurements_panel()

    def build_control_tab(self):
        tab = self.tab_control
        ctk.CTkLabel(tab, text="Módulo de Telecomando e Intertravamentos Lógicos CILO (230kV)", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=12)

        self.lbl_cilo_feedback = ctk.CTkLabel(
            tab,
            text="CILO ATIVO: Intertravamentos acoplados aos estados reais de 52L1, 52L2, 89BP e 89T1 no unifilar.",
            font=ctk.CTkFont(size=11, family="Consolas"),
            text_color="#64b5f6"
        )
        self.lbl_cilo_feedback.pack(pady=(0, 8))

        frame_cmds = ctk.CTkScrollableFrame(tab, fg_color="#1f1f1f", height=420)
        frame_cmds.pack(fill="both", expand=True, padx=20, pady=10)

        ctk.CTkLabel(frame_cmds, text="Comandos Diretos Independentes (Destaque invertido conforme o estado atual):", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=15, pady=10)

        self.control_buttons = {}

        for bay_id in ["52L1", "52L2", "89BP", "89T1"]:
            data = self.bay_status[bay_id]
            sub = ctk.CTkFrame(frame_cmds, fg_color="#262626")
            sub.pack(fill="x", padx=15, pady=5)
            ctk.CTkLabel(sub, text=f"{data['name']} (Un: {data['voltage']}kV) | Latência: {data['latency']}ms", font=ctk.CTkFont(size=11, family="Consolas")).pack(side="left", padx=10, pady=10)

            btn_box = ctk.CTkFrame(sub, fg_color="transparent")
            btn_box.pack(side="right", padx=10, pady=5)

            btn_abrir = ctk.CTkButton(btn_box, text="ABRIR", width=80, command=lambda b=bay_id: self.execute_command(b, False))
            btn_abrir.pack(side="left", padx=5)

            btn_fechar = ctk.CTkButton(btn_box, text="FECHAR", width=80, command=lambda b=bay_id: self.execute_command(b, True))
            btn_fechar.pack(side="left", padx=5)

            self.control_buttons[bay_id] = {"abrir": btn_abrir, "fechar": btn_fechar}

        self.update_control_buttons_visual()

    def update_control_buttons_visual(self):
        open_red = "#c62828"
        open_red_hover = "#9e1c1c"
        close_green = "#1b8a4b"
        close_green_hover = "#146c3a"
        disabled_gray = "#4a4a4a"

        with self.state_lock:
            states = {bay_id: self.bay_status[bay_id]["closed"] for bay_id in self.control_buttons}

        for bay_id, btns in self.control_buttons.items():
            is_closed = states[bay_id]
            if is_closed:
                btns["abrir"].configure(fg_color=open_red, hover_color=open_red_hover, text_color="white", border_width=2, border_color="#ef9a9a")
                btns["fechar"].configure(fg_color=disabled_gray, hover_color=disabled_gray, text_color="#9e9e9e", border_width=0)
            else:
                btns["fechar"].configure(fg_color=close_green, hover_color=close_green_hover, text_color="white", border_width=2, border_color="#a5d6a7")
                btns["abrir"].configure(fg_color=disabled_gray, hover_color=disabled_gray, text_color="#9e9e9e", border_width=0)

    def build_protection_tab(self):
        tab = self.tab_prot
        tab.grid_rowconfigure(3, weight=1)
        tab.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(tab, text="Módulo de Proteção ANSI Completa - Funções Dedicadas + 81U / 81O", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, pady=8)

        p_frame = ctk.CTkFrame(tab, fg_color="#1f1f1f")
        p_frame.grid(row=1, column=0, sticky="ew", padx=20, pady=4)

        self.lbl_prot_status = ctk.CTkLabel(
            p_frame,
            text="Relés ANSI (50/51, 21, 87T, 67, 25, 59, 81U, 81O): OPERANDO DENTRO DOS LIMITES",
            font=ctk.CTkFont(size=11, family="Consolas"),
            text_color="#00ff00"
        )
        self.lbl_prot_status.pack(padx=20, pady=10)

        btn_grid = ctk.CTkFrame(p_frame, fg_color="transparent")
        btn_grid.pack(padx=20, pady=(0, 10))

        ctk.CTkButton(btn_grid, text="Trip 50/51", fg_color="#c0392b", width=95, command=lambda: self.simulate_ansi_trip("50/51", "Abertura 52L1 por Sobrecorrente")).pack(side="left", padx=3)
        ctk.CTkButton(btn_grid, text="Trip 87T", fg_color="#c0392b", width=95, command=lambda: self.simulate_ansi_trip("87T", "Trip Diferencial TR1")).pack(side="left", padx=3)
        ctk.CTkButton(btn_grid, text="Trip 21", fg_color="#d35400", width=95, command=lambda: self.simulate_ansi_trip("21", "Proteção de Distância Zona 1")).pack(side="left", padx=3)
        ctk.CTkButton(btn_grid, text="Trip 67", fg_color="#e67e22", width=95, command=lambda: self.simulate_ansi_trip("67", "Sobrecorrente Direcional")).pack(side="left", padx=3)
        ctk.CTkButton(btn_grid, text="Teste Falha 25", fg_color="#8e44ad", width=115, command=self.simulate_ansi25_failure).pack(side="left", padx=3)
        ctk.CTkButton(btn_grid, text="Normalizar 25", fg_color="#16a085", width=105, command=self.reset_ansi25).pack(side="left", padx=3)
        ctk.CTkButton(btn_grid, text="Trip 59", fg_color="#2980b9", width=95, command=lambda: self.simulate_ansi_trip("59", "Proteção de Sobretensão 230kV")).pack(side="left", padx=3)

        f81_frame = ctk.CTkFrame(tab, fg_color="#1b222c")
        f81_frame.grid(row=2, column=0, sticky="ew", padx=20, pady=6)

        ctk.CTkLabel(f81_frame, text="Ajustes & Simulação Frequência ANSI 81U (Subfrequência) / 81O (Sobrefrequência):", font=ctk.CTkFont(size=12, weight="bold"), text_color="#ffd600").pack(anchor="w", padx=12, pady=(8, 4))

        row_cfg = ctk.CTkFrame(f81_frame, fg_color="transparent")
        row_cfg.pack(fill="x", padx=12, pady=4)

        ctk.CTkLabel(row_cfg, text="81U Pickup (Hz):", font=ctk.CTkFont(size=11, family="Consolas")).pack(side="left", padx=(0, 4))
        self.entry_81u_hz = ctk.CTkEntry(row_cfg, width=65)
        self.entry_81u_hz.insert(0, "59.50")
        self.entry_81u_hz.pack(side="left", padx=(0, 10))

        ctk.CTkLabel(row_cfg, text="81U Delay (s):", font=ctk.CTkFont(size=11, family="Consolas")).pack(side="left", padx=(0, 4))
        self.entry_81u_t = ctk.CTkEntry(row_cfg, width=55)
        self.entry_81u_t.insert(0, "0.50")
        self.entry_81u_t.pack(side="left", padx=(0, 14))

        ctk.CTkLabel(row_cfg, text="81O Pickup (Hz):", font=ctk.CTkFont(size=11, family="Consolas")).pack(side="left", padx=(0, 4))
        self.entry_81o_hz = ctk.CTkEntry(row_cfg, width=65)
        self.entry_81o_hz.insert(0, "60.50")
        self.entry_81o_hz.pack(side="left", padx=(0, 10))

        ctk.CTkLabel(row_cfg, text="81O Delay (s):", font=ctk.CTkFont(size=11, family="Consolas")).pack(side="left", padx=(0, 4))
        self.entry_81o_t = ctk.CTkEntry(row_cfg, width=55)
        self.entry_81o_t.insert(0, "0.50")
        self.entry_81o_t.pack(side="left", padx=(0, 10))

        ctk.CTkButton(row_cfg, text="Aplicar Ajustes 81", width=120, fg_color="#16a085", command=self.apply_81_settings).pack(side="left", padx=4)

        row_sim = ctk.CTkFrame(f81_frame, fg_color="transparent")
        row_sim.pack(fill="x", padx=12, pady=(4, 10))

        ctk.CTkLabel(row_sim, text="Freq. Simulada (Hz):", font=ctk.CTkFont(size=11, family="Consolas")).pack(side="left", padx=(0, 6))
        self.slider_freq = ctk.CTkSlider(row_sim, from_=57.5, to=62.5, number_of_steps=100, width=180, command=self._on_freq_slider)
        self.slider_freq.set(60.0)
        self.slider_freq.pack(side="left", padx=4)

        self.lbl_freq_val = ctk.CTkLabel(row_sim, text="60.00 Hz (Nominal)", font=ctk.CTkFont(size=11, family="Consolas"), text_color="#00ff00")
        self.lbl_freq_val.pack(side="left", padx=8)

        ctk.CTkButton(row_sim, text="Simular Afundamento (81U)", width=155, fg_color="#c0392b", command=self.trigger_81u_test).pack(side="left", padx=4)
        ctk.CTkButton(row_sim, text="Simular Elevação (81O)", width=145, fg_color="#d35400", command=self.trigger_81o_test).pack(side="left", padx=4)
        ctk.CTkButton(row_sim, text="Retomar 60 Hz", width=110, fg_color="#2980b9", command=self.reset_freq_nominal).pack(side="left", padx=4)

        log_frame = ctk.CTkFrame(tab, fg_color="#141414")
        log_frame.grid(row=3, column=0, sticky="nsew", padx=20, pady=8)
        log_frame.grid_rowconfigure(1, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(log_frame, text="Área de Registros e Logs de Disparos de Todas as Funções ANSI (Trip Log / SOE):", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=0, sticky="w", padx=10, pady=5)

        self.prot_log_box = ctk.CTkTextbox(log_frame, font=ctk.CTkFont(family="Consolas", size=10), fg_color="#1a1a1a")
        self.prot_log_box.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.prot_log_box.insert("0.0", f"[{datetime.now().strftime('%H:%M:%S')}] [PROT] Matriz de relés ANSI + 81U/81O armada na subestação 230kV.\n")
        self.prot_log_box.configure(state="disabled")

    def apply_81_settings(self):
        try:
            u_hz = float(self.entry_81u_hz.get().replace(",", "."))
            u_t = max(0.1, float(self.entry_81u_t.get().replace(",", ".")))
            o_hz = float(self.entry_81o_hz.get().replace(",", "."))
            o_t = max(0.1, float(self.entry_81o_t.get().replace(",", ".")))

            if u_hz >= o_hz:
                self.log_alarm("[PROT 81] Ajuste inválido: Pickup 81U deve ser menor que Pickup 81O.\n")
                return

            with self.state_lock:
                self.prot_81["81U_pickup"] = u_hz
                self.prot_81["81U_delay"] = u_t
                self.prot_81["81O_pickup"] = o_hz
                self.prot_81["81O_delay"] = o_t
                self.prot_81["81U_tripped"] = False
                self.prot_81["81O_tripped"] = False

            if hasattr(self, "hline_81u") and hasattr(self, "hline_81o"):
                self.hline_81u.set_ydata([u_hz, u_hz])
                self.hline_81o.set_ydata([o_hz, o_hz])
                self.canvas.draw()

            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            msg = f"[{ts}] [PROT 81] Ajustes aplicados: 81U={u_hz:.2f}Hz ({u_t:.2f}s) | 81O={o_hz:.2f}Hz ({o_t:.2f}s).\n"
            self.log_prot(msg)
            self.log_soe(msg)
            self.send_udp_state_to_c()
        except Exception:
            self.log_alarm("[PROT 81] Erro ao ler valores numéricos de 81U / 81O.\n")

    def _on_freq_slider(self, val):
        with self.state_lock:
            self.freq_override_active = True
            self.freq_target_hz = round(float(val), 2)
            target = self.freq_target_hz
        self.lbl_freq_val.configure(text=f"{target:.2f} Hz (Manual)")

    def trigger_81u_test(self):
        with self.state_lock:
            target = min(self.prot_81["81U_pickup"] - 0.35, 59.15)
            target = max(57.50, round(target, 2))
            self.freq_override_active = True
            self.freq_target_hz = target
        self.slider_freq.set(target)
        self.lbl_freq_val.configure(text=f"{target:.2f} Hz (Teste 81U)", text_color="#e74c3c")

    def trigger_81o_test(self):
        with self.state_lock:
            target = max(self.prot_81["81O_pickup"] + 0.35, 60.85)
            target = min(62.50, round(target, 2))
            self.freq_override_active = True
            self.freq_target_hz = target
        self.slider_freq.set(target)
        self.lbl_freq_val.configure(text=f"{target:.2f} Hz (Teste 81O)", text_color="#f39c12")

    def reset_freq_nominal(self):
        with self.state_lock:
            self.freq_override_active = False
            self.freq_target_hz = 60.0
            self.prot_81["81U_tripped"] = False
            self.prot_81["81O_tripped"] = False
            self.prot_81["81U_timer"] = 0.0
            self.prot_81["81O_timer"] = 0.0
        self.slider_freq.set(60.0)
        self.lbl_freq_val.configure(text="60.00 Hz (Nominal)", text_color="#00ff00")
        self.send_udp_state_to_c()

    def _evaluate_ansi_81(self, dt_sec):
        pending_trips = []
        with self.state_lock:
            if not self.has_any_voltage_reference():
                self.prot_81["81U_timer"] = 0.0
                self.prot_81["81O_timer"] = 0.0
                self.prot_81["81U_pickup_active"] = False
                self.prot_81["81O_pickup_active"] = False
                return

            f_now = self.freq_hz

            if self.prot_81["81U_enabled"] and f_now <= self.prot_81["81U_pickup"]:
                self.prot_81["81U_pickup_active"] = True
                self.prot_81["81U_timer"] += dt_sec
                if self.prot_81["81U_timer"] >= self.prot_81["81U_delay"] and not self.prot_81["81U_tripped"]:
                    self.prot_81["81U_tripped"] = True
                    pending_trips.append(("81U", f"Subfrequência ({f_now:.2f} Hz <= {self.prot_81['81U_pickup']:.2f} Hz)"))
            else:
                self.prot_81["81U_pickup_active"] = False
                self.prot_81["81U_timer"] = 0.0

            if self.prot_81["81O_enabled"] and f_now >= self.prot_81["81O_pickup"]:
                self.prot_81["81O_pickup_active"] = True
                self.prot_81["81O_timer"] += dt_sec
                if self.prot_81["81O_timer"] >= self.prot_81["81O_delay"] and not self.prot_81["81O_tripped"]:
                    self.prot_81["81O_tripped"] = True
                    pending_trips.append(("81O", f"Sobrefrequência ({f_now:.2f} Hz >= {self.prot_81['81O_pickup']:.2f} Hz)"))
            else:
                self.prot_81["81O_pickup_active"] = False
                self.prot_81["81O_timer"] = 0.0

        for ansi_code, desc in pending_trips:
            self.simulate_ansi_trip(ansi_code, desc)

    def build_alarms_tab(self):
        tab = self.tab_alarms
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(tab, text="Painel Annunciator - Alertas e Faltas Críticas (IEC 61850)", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, pady=10)

        self.alarm_box = ctk.CTkTextbox(tab, font=ctk.CTkFont(family="Consolas", size=11))
        self.alarm_box.grid(row=1, column=0, sticky="nsew", padx=15, pady=5)
        self.alarm_box.insert("0.0", f"[{datetime.now().strftime('%H:%M:%S')}] [SYSTEM] Supervisório SCADA 230kV iniciado com sucesso.\n")
        self.alarm_box.configure(state="disabled")

        ctk.CTkButton(tab, text="Reconhecer Alarmes (ACK)", fg_color="#f39c12", text_color="black", command=self.ack_alarms).grid(row=2, column=0, pady=10)

    def build_trends_tab(self):
        tab = self.tab_trends
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)

        header_tr = ctk.CTkFrame(tab, fg_color="transparent")
        header_tr.grid(row=0, column=0, sticky="ew", padx=15, pady=5)

        ctk.CTkLabel(header_tr, text="Gráficos de Tendência Estilo SAGE (Corrente, Tensão & Frequência Hz)", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")

        ctrl_frame = ctk.CTkFrame(header_tr, fg_color="transparent")
        ctrl_frame.pack(side="right")

        self.btn_pause_trend = ctk.CTkButton(ctrl_frame, text="Pausar / Analisar", width=110, command=self.toggle_pause_trend)
        self.btn_pause_trend.pack(side="left", padx=5)

        ctk.CTkButton(ctrl_frame, text="◀ Histórico", width=80, fg_color="#7f8c8d", command=lambda: self.pan_history(-5)).pack(side="left", padx=2)
        ctk.CTkButton(ctrl_frame, text="Histórico ▶", width=80, fg_color="#7f8c8d", command=lambda: self.pan_history(5)).pack(side="left", padx=2)

        ctk.CTkButton(ctrl_frame, text="◀ Pena 1", width=70, command=lambda: self.move_cursor(1, -1)).pack(side="left", padx=2)
        ctk.CTkButton(ctrl_frame, text="Pena 1 ▶", width=70, command=lambda: self.move_cursor(1, 1)).pack(side="left", padx=2)
        ctk.CTkButton(ctrl_frame, text="◀ Pena 2", width=70, command=lambda: self.move_cursor(2, -1)).pack(side="left", padx=2)
        ctk.CTkButton(ctrl_frame, text="Pena 2 ▶", width=70, command=lambda: self.move_cursor(2, 1)).pack(side="left", padx=2)

        self.fig, self.ax1 = plt.subplots(figsize=(6, 3.2), dpi=100)
        self.fig.patch.set_facecolor('#1a1a1a')
        self.ax1.set_facecolor('#111111')

        self.ax2 = self.ax1.twinx()
        self.ax3 = self.ax1.twinx()
        self.ax3.spines["right"].set_position(("axes", 1.09))

        self.line1, = self.ax1.plot(self.x_data, self.y_curr, color='#3498db', label='Corrente L1 (A)')
        self.line2, = self.ax2.plot(self.x_data, self.y_volt, color='#e67e22', label='Tensão Nominal (kV)')
        self.line3, = self.ax3.plot(self.x_data, self.y_freq, color='#00e5ff', linewidth=1.6, label='Frequência (Hz)')

        self.hline_81u = self.ax3.axhline(y=self.prot_81["81U_pickup"], color='#ff5252', linestyle=':', linewidth=1.1, label='Ajuste 81U (Hz)')
        self.hline_81o = self.ax3.axhline(y=self.prot_81["81O_pickup"], color='#ffd600', linestyle=':', linewidth=1.1, label='Ajuste 81O (Hz)')

        self.ax1.set_ylabel('Corrente [A]', color='#3498db', fontsize=9, fontweight='bold')
        self.ax2.set_ylabel('Tensão [kV]', color='#e67e22', fontsize=9, fontweight='bold')
        self.ax3.set_ylabel('Frequência [Hz]', color='#00e5ff', fontsize=9, fontweight='bold')
        self.ax1.set_xlabel('Buffer Amostral Histórico (Tempo)', color='white', fontsize=9)

        self.ax1.set_xlim(self.view_start, self.view_start + self.window_size)
        self.ax3.set_ylim(57.0, 63.0)

        self.v1 = self.ax1.axvline(x=self.cursor_x1, color='#e74c3c', linestyle='--', linewidth=2, label='Pena 1 (Início Falta)')
        self.v2 = self.ax1.axvline(x=self.cursor_x2, color='#00ff00', linestyle='--', linewidth=2, label='Pena 2 (Fim Falta)')

        self.ax1.tick_params(colors='white', labelsize=8)
        self.ax2.tick_params(colors='white', labelsize=8)
        self.ax3.tick_params(colors='#00e5ff', labelsize=8)
        self.ax1.xaxis.label.set_color('white')
        for spine in self.ax1.spines.values():
            spine.set_color('#555555')
        for spine in self.ax2.spines.values():
            spine.set_color('#555555')
        for spine in self.ax3.spines.values():
            spine.set_color('#555555')

        lines_1, labels_1 = self.ax1.get_legend_handles_labels()
        lines_2, labels_2 = self.ax2.get_legend_handles_labels()
        lines_3, labels_3 = self.ax3.get_legend_handles_labels()
        self.ax1.legend(lines_1 + lines_2 + lines_3, labels_1 + labels_2 + labels_3, loc='upper left', fontsize=7, facecolor='#1f1f1f', labelcolor='white')

        self.fig.subplots_adjust(right=0.82)

        self.canvas = FigureCanvasTkAgg(self.fig, master=tab)
        self.canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew", padx=10, pady=5)

        self.toolbar_frame = ctk.CTkFrame(tab, fg_color="transparent")
        self.toolbar_frame.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 5))
        self.toolbar = NavigationToolbar2Tk(self.canvas, self.toolbar_frame)
        self.toolbar.update()

    def pan_history(self, delta):
        if not self.is_paused:
            self.log_alarm("[ANÁLISE SAGE] Pause o gráfico para navegar livremente pelo histórico de tempo.\n")
            return

        new_start = self.view_start + delta
        max_start = self.buffer_size - self.window_size
        self.view_start = max(0, min(max_start, new_start))

        self.ax1.set_xlim(self.view_start, self.view_start + self.window_size)
        self.canvas.draw()
        self.log_alarm(f"[ANÁLISE SAGE] Deslocamento temporal do histórico: Janela exibida de t={self.view_start} até t={self.view_start + self.window_size}s.\n")

    def move_cursor(self, pena_id, delta):
        max_idx = self.buffer_size - 1
        if pena_id == 1:
            self.cursor_x1 = max(0, min(max_idx, self.cursor_x1 + delta))
            self.v1.set_xdata([self.cursor_x1, self.cursor_x1])
        else:
            self.cursor_x2 = max(0, min(max_idx, self.cursor_x2 + delta))
            self.v2.set_xdata([self.cursor_x2, self.cursor_x2])

        self.canvas.draw()

        dt_diff = abs(self.cursor_x2 - self.cursor_x1)
        curr_p1 = self.y_curr[self.cursor_x1]
        volt_p1 = self.y_volt[self.cursor_x1]
        freq_p1 = self.y_freq[self.cursor_x1]
        curr_p2 = self.y_curr[self.cursor_x2]
        volt_p2 = self.y_volt[self.cursor_x2]
        freq_p2 = self.y_freq[self.cursor_x2]

        self.log_alarm(
            f"[ANÁLISE SAGE] Δt={dt_diff}s | Pena 1 (idx {self.cursor_x1}): {curr_p1:.1f}A, {volt_p1:.2f}kV, {freq_p1:.2f}Hz | "
            f"Pena 2 (idx {self.cursor_x2}): {curr_p2:.1f}A, {volt_p2:.2f}kV, {freq_p2:.2f}Hz\n"
        )

    def build_nodes_tab(self):
        tab = self.tab_nodes
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(tab, text="Árvore de Nós Lógicos IEC 61850 (Subestação 230kV — GOOSE / SV / MMS)", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, pady=10)

        self.tree_box = ctk.CTkTextbox(tab, font=ctk.CTkFont(family="Consolas", size=11), fg_color="#111111")
        self.tree_box.grid(row=1, column=0, sticky="nsew", padx=15, pady=10)
        self.refresh_nodes_tree()

    def refresh_nodes_tree(self):
        if not hasattr(self, "tree_box"):
            return
        with self.mms_lock:
            bind_str = f"{self.mms_bind_ip}:{self.mms_port_active}" if (self.mms_running and self.mms_port_active and self.mms_bind_ip) else "PARADO"
        with self.sv_lock:
            sv_info = f"ATIVO ({self.sv_id} | smpCnt={self.sv_smp_cnt})" if self.sv_running else "INATIVO"
        with self.goose_lock:
            st_num = self.goose_st_num
            sq_num = self.goose_sq_num
            ev_id = self.goose_event_id
        m = self._compute_electrical_measurements()
        with self.state_lock:
            st_52l1 = 'CLOSED' if self.bay_status['52L1']['closed'] else 'OPEN'
            st_89bp = 'CLOSED' if self.bay_status['89BP']['closed'] else 'OPEN'
            st_89t1 = 'CLOSED' if self.bay_status['89T1']['closed'] else 'OPEN'
            u81_t = self.prot_81['81U_tripped']
            u81_p = self.prot_81['81U_pickup']
            o81_t = self.prot_81['81O_tripped']
            o81_p = self.prot_81['81O_pickup']

        mms_info = f"TCP {bind_str}"
        tree_text = (
            "📁 E230kV_Substation\n"
            f" ├─ 🌐 MMS Server (IEC 61850-8-1): {mms_info}\n"
            f" ├─ 📡 Sampled Values (IEC 61850-9-2LE): {sv_info}\n"
            " └─ 📁 Bay_L1_TR1 (230/13.8kV)\n"
            f"    ├─ 📄 XCBR1.Pos.stVal = {st_52l1} (52L1)\n"
            f"    ├─ 📄 XSWI1_BP.Pos.stVal = {st_89bp} (89BP)\n"
            f"    ├─ 📄 XSWI2_T1.Pos.stVal = {st_89t1} (89T1)\n"
            f"    ├─ 📄 CSWI1.Pos.ctlModel = direct-with-normal-security (UDP {UDP_C_SERVER_PORT}/{UDP_PY_CMD_PORT})\n"
            f"    ├─ 📄 MMXU1.Hz.mag.f = {m['freq_hz']:.2f} Hz | V = {m['voltage_kv']:.1f} kV | I = {m['current_a']:.1f} A | P = {m['p_mw']:.2f} MW\n"
            f"    ├─ 📄 PTUF1 (ANSI 81U).Op.general = {u81_t} (Pickup: {u81_p:.2f} Hz)\n"
            f"    ├─ 📄 PTOF1 (ANSI 81O).Op.general = {o81_t} (Pickup: {o81_p:.2f} Hz)\n"
            f"    └─ 🌐 GOOSE Dataset (stNum={st_num}, sqNum={sq_num}, Evento={ev_id})\n"
        )
        self.tree_box.configure(state="normal")
        self.tree_box.delete("0.0", "end")
        self.tree_box.insert("0.0", tree_text)
        self.tree_box.configure(state="disabled")

    def build_soe_tab(self):
        tab = self.tab_soe
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(tab, text="Logger de Sequência de Eventos (SOE - Sequence of Events)", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, pady=10)

        self.soe_box = ctk.CTkTextbox(tab, font=ctk.CTkFont(family="Consolas", size=10), fg_color="#111111")
        self.soe_box.grid(row=1, column=0, sticky="nsew", padx=15, pady=10)
        self.soe_box.insert("0.0", f"[{datetime.now().strftime('%H:%M:%S.000')}] [SOE] Inicialização completa dos relés ANSI, 81U/81O e lógica CILO.\n")
        self.soe_box.configure(state="disabled")

    def _get_source_mac(self, iface_name):
        resolved = _resolve_scapy_iface(iface_name)
        if SCAPY_AVAILABLE and resolved and callable(get_if_hwaddr):
            try:
                mac = get_if_hwaddr(resolved)
                if mac and mac != "00:00:00:00:00:00":
                    return mac
            except Exception:
                pass
        return "02:42:ac:11:00:02"

    @staticmethod
    def _ber_length(length):
        if length < 0x80:
            return bytes((length,))
        raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
        return bytes((0x80 | len(raw),)) + raw

    @classmethod
    def _ber_tlv_bytes(cls, tag, value):
        return bytes((tag,)) + cls._ber_length(len(value)) + value

    @staticmethod
    def _ber_integer(value):
        raw = int(value).to_bytes(max(1, (int(value).bit_length() + 7) // 8), "big")
        return (b"\x00" + raw) if raw[0] & 0x80 else raw

    @staticmethod
    def _mms_dbpos(closed):
        # MMS Dbpos é BIT STRING de 2 bits: off=01, on=10.
        return b"\x84\x02\x06" + (b"\x80" if closed else b"\x40")

    @staticmethod
    def _mms_float32(value):
        # MMS FLOAT: primeiro octeto indica largura (32 bits), seguido do IEEE-754.
        return b"\x87\x05\x08" + struct.pack(">f", float(value))

    @staticmethod
    def _mms_boolean(value):
        return b"\x83\x01" + (b"\xff" if bool(value) else b"\x00")

    def _dsbay_snapshot(self):
        with self.state_lock:
            b = self.bay_status
            p = self.prot_81
            return (
                bool(b["52L1"]["closed"]),
                bool(b["52L2"]["closed"]),
                bool(b["89BP"]["closed"]),
                bool(b["89T1"]["closed"]),
                float(self.freq_hz),
                float(self.transf_status.get("voltage", 230.0)),
                float(self.transf_status.get("current", 0.0)),
                bool(p["81U_tripped"]),
                bool(p["81O_tripped"]),
            )

    def _send_dsbay_goose_frame(self, iface_name, values, st_num, sq_num):
        if not SCAPY_AVAILABLE:
            raise RuntimeError("Scapy/Npcap indisponível")
        iface = _resolve_scapy_iface(iface_name)
        if not iface:
            raise RuntimeError("Interface Npcap não resolvida")
        mac = self.dsbay_goose_dst_mac
        if len(mac.split(":")) != 6:
            raise ValueError("MAC multicast GOOSE inválido")
        dst_mac = mac
        now = time.time()
        sec = int(now)
        fraction = int((now - sec) * (1 << 24)) & 0xFFFFFF
        timestamp = sec.to_bytes(4, "big") + fraction.to_bytes(3, "big") + b"\x00"
        gocb = self._ber_tlv_bytes(0x80, b"E230kV_SubstationBay_L1_TR1/LLN0$GO$gcb01")
        tal = self._ber_tlv_bytes(0x81, int(self.dsbay_goose_tal_ms).to_bytes(2, "big"))
        dataset = self._ber_tlv_bytes(0x82, b"E230kV_SubstationBay_L1_TR1/LLN0$dsBay")
        goid = self._ber_tlv_bytes(0x83, b"DS_BAY_230KV")
        t = self._ber_tlv_bytes(0x84, timestamp)
        st = self._ber_tlv_bytes(0x85, self._ber_integer(st_num))
        sq = self._ber_tlv_bytes(0x86, self._ber_integer(sq_num))
        simulation = self._ber_tlv_bytes(0x87, b"\x00")
        conf = self._ber_tlv_bytes(0x88, int(self.dsbay_goose_conf_rev).to_bytes(1, "big"))
        nds = self._ber_tlv_bytes(0x89, b"\x00")
        num = self._ber_tlv_bytes(0x8A, b"\x09")
        data = b"".join((
            self._mms_dbpos(values[0]), self._mms_dbpos(values[1]),
            self._mms_dbpos(values[2]), self._mms_dbpos(values[3]),
            self._mms_float32(values[4]), self._mms_float32(values[5]),
            self._mms_float32(values[6]), self._mms_boolean(values[7]),
            self._mms_boolean(values[8]),
        ))
        all_data = self._ber_tlv_bytes(0xAB, data)
        pdu = self._ber_tlv_bytes(0x61, gocb + tal + dataset + goid + t + st + sq + simulation + conf + nds + num + all_data)
        apdu_length = len(pdu) + 8
        ethernet_payload = int(self.dsbay_goose_app_id).to_bytes(2, "big") + apdu_length.to_bytes(2, "big") + b"\x00\x00\x00\x00" + pdu
        src_mac = self._get_source_mac(iface)
        sendp(Ether(src=src_mac, dst=dst_mac, type=0x88B8) / Raw(load=ethernet_payload), iface=iface, verbose=False)

    def start_dsbay_goose_publisher(self):
        if not SCAPY_AVAILABLE:
            self.log_alarm("[GOOSE dsBay] Scapy/Npcap indisponível.\n")
            return False
        iface_name = _clean_text(self._selected_iface_name or self.interface_selecionada.get())
        if not iface_name:
            self.log_alarm("[GOOSE dsBay] Selecione uma interface de rede.\n")
            return False
        with self.dsbay_goose_lock:
            if self.dsbay_goose_running:
                return True
            self.dsbay_goose_running = True
            self.dsbay_goose_last_values = None
            self.dsbay_goose_st_num = max(1, self.dsbay_goose_st_num)
            self.dsbay_goose_sq_num = 0
        self.dsbay_goose_thread = threading.Thread(target=self._loop_dsbay_goose_publisher, daemon=True, name="GOOSE-dsBay")
        self.dsbay_goose_thread.start()
        self.log_soe("[GOOSE dsBay] Publicador iniciado; APPID=0x0001; DataSet=dsBay; 9 membros.\n")
        return True

    def stop_dsbay_goose_publisher(self):
        with self.dsbay_goose_lock:
            was_running = self.dsbay_goose_running
            self.dsbay_goose_running = False
        if was_running and hasattr(self, "soe_box"):
            try:
                self.log_soe("[GOOSE dsBay] Publicador parado.\n")
            except Exception:
                pass

    def _loop_dsbay_goose_publisher(self):
        while self.running:
            with self.dsbay_goose_lock:
                if not self.dsbay_goose_running:
                    break
            try:
                iface = _clean_text(self._selected_iface_name or self.interface_selecionada.get())
                values = self._dsbay_snapshot()
                with self.dsbay_goose_lock:
                    changed = values != self.dsbay_goose_last_values
                    if changed:
                        self.dsbay_goose_st_num += 1
                        self.dsbay_goose_sq_num = 0
                        self.dsbay_goose_last_values = values
                    else:
                        self.dsbay_goose_sq_num += 1
                    st_num = self.dsbay_goose_st_num
                    sq_num = self.dsbay_goose_sq_num
                self._send_dsbay_goose_frame(iface, values, st_num, sq_num)
            except Exception as exc:
                self._report_protocol_error("GOOSE-dsBay", exc)
            time.sleep(1.0)
        with self.dsbay_goose_lock:
            self.dsbay_goose_running = False

    def toggle_dsbay_goose_publisher(self):
        with self.dsbay_goose_lock:
            active = self.dsbay_goose_running
        if active:
            self.stop_dsbay_goose_publisher()
            return False
        return self.start_dsbay_goose_publisher()

    def _build_and_send_goose_frame(
        self, iface_name, event_id, st_num, sq_num, val_bool, tal_ms=2000,
        gocb_ref="E230kV_Substation/LLN0$GO$gcb01",
        dat_set="E230kV_Substation/LLN0$DS_Bay", app_id=0x0001,
        dst_mac=GOOSE_MULTICAST_MAC, dbpos_value=None
    ):
        resolved_iface = _resolve_scapy_iface(iface_name)
        gocb_ref = self._ber_tlv(b'\x80', gocb_ref.encode('ascii'))
        time_live = self._ber_tlv(b'\x81', int(tal_ms).to_bytes(2, 'big'))
        dat_set = self._ber_tlv(b'\x82', dat_set.encode('ascii'))
        go_id = self._ber_tlv(b'\x83', event_id.encode('ascii', errors='ignore')[:64])

        now_sec = int(time.time())
        frac_24 = int((time.time() - now_sec) * (1 << 24)) & 0xFFFFFF
        utc_bytes = now_sec.to_bytes(4, 'big') + frac_24.to_bytes(3, 'big') + b'\x00'
        t_elem = self._ber_tlv(b'\x84', utc_bytes)

        st_elem = self._ber_tlv(b'\x85', int(st_num).to_bytes(4, 'big').lstrip(b'\x00') or b'\x00')
        sq_elem = self._ber_tlv(b'\x86', int(sq_num).to_bytes(4, 'big').lstrip(b'\x00') or b'\x00')
        sim_elem = self._ber_tlv(b'\x87', b'\x00')
        conf_rev = self._ber_tlv(b'\x88', b'\x01')
        nds_com = self._ber_tlv(b'\x89', b'\x00')
        num_entries = self._ber_tlv(b'\x8A', b'\x01')

        if dbpos_value is None:
            value_bytes = b'\xff' if val_bool else b'\x00'
            data_value = self._ber_tlv(b'\x83', value_bytes)
        else:
            data_value = self._ber_tlv(b'\x85', int(dbpos_value).to_bytes(1, 'big'))
        all_data = self._ber_tlv(b'\xAB', data_value)

        pdu_content = (
            gocb_ref + time_live + dat_set + go_id + t_elem +
            st_elem + sq_elem + sim_elem + conf_rev + nds_com +
            num_entries + all_data
        )
        goose_pdu = self._ber_tlv(b'\x61', pdu_content)

        pdu_total_len = len(goose_pdu) + 8
        fixed_header = int(app_id).to_bytes(2, 'big') + pdu_total_len.to_bytes(2, 'big') + b'\x00\x00\x00\x00'
        payload_completo = fixed_header + goose_pdu

        src_mac = self._get_source_mac(resolved_iface)
        ether_frame = Ether(src=src_mac, dst=dst_mac, type=0x88B8) / Raw(load=payload_completo)
        sendp(ether_frame, iface=resolved_iface, verbose=False)

    def _publish_switch_goose(self, force_heartbeat=False):
        if not SCAPY_AVAILABLE:
            return
        iface = _clean_text(self._selected_iface_name or self.interface_selecionada.get())
        if not iface:
            return

        with self.state_lock:
            current = {
                "89BP": bool(self.bay_status["89BP"]["closed"]),
                "89T1": bool(self.bay_status["89T1"]["closed"]),
            }

        configs = {
            "89BP": ("E230kV_Substation/LLN0$GO$gcb89BP", "E230kV_Substation/LLN0$ds89BP", 0x0002, "01:0c:cd:01:00:02"),
            "89T1": ("E230kV_Substation/LLN0$GO$gcb89T1", "E230kV_Substation/LLN0$ds89T1", 0x0003, "01:0c:cd:01:00:03"),
        }
        for bay_id, closed in current.items():
            with self.goose_lock:
                state = self.goose_switches[bay_id]
                changed = closed != state["closed"]
                if changed:
                    state["closed"] = closed
                    state["st_num"] += 1
                    state["sq_num"] = 0
                elif force_heartbeat:
                    state["sq_num"] += 1
                else:
                    continue
                st_num = state["st_num"]
                sq_num = state["sq_num"]

            gocb_ref, dat_set, app_id, dst_mac = configs[bay_id]
            try:
                self._build_and_send_goose_frame(
                    iface, f"POS_{bay_id}", st_num, sq_num, closed, tal_ms=4000,
                    gocb_ref=gocb_ref, dat_set=dat_set, app_id=app_id,
                    dst_mac=dst_mac, dbpos_value=2 if closed else 1
                )
            except Exception as exc:
                self._report_protocol_error(f"GOOSE-{bay_id}", exc)

    def enviar_pacote_goose(self, evento, status):
        if not SCAPY_AVAILABLE:
            return
        evento_upper = str(evento).upper()
        status_upper = str(status).upper()
        is_false_event = (
            evento_upper.startswith("TRIP_")
            or "TRIP" in evento_upper
            or any(tag in status_upper for tag in ("ABERTO", "ALERTA", "TRIP"))
        )
        val_bool = not is_false_event
        iface_escolhida = _clean_text(self.interface_selecionada.get() or self._selected_iface_name)
        if not iface_escolhida:
            return

        with self.goose_lock:
            self.goose_st_num += 1
            self.goose_sq_num = 0
            self.goose_event_id = evento
            self.goose_val_bool = val_bool
            self.goose_last_change_ts = time.time()
            st_atual = self.goose_st_num
            sq_atual = self.goose_sq_num

        # Não enviar no gcb01 legado; o APPID 0x0001 é reservado ao DataSet dsBay.
        self._publish_switch_goose(force_heartbeat=False)

    def _loop_heartbeat_goose(self):
        while self.running:
            time.sleep(2.0)
            if not self.running or not SCAPY_AVAILABLE:
                continue
            iface_escolhida = _clean_text(self._selected_iface_name or self.interface_selecionada.get())
            if not iface_escolhida:
                continue

            # O GOOSE genérico antigo não publica mais no gcb01: esse APPID/DataSet
            # pertence exclusivamente ao publicador dsBay iniciado pelo operador.
            self._publish_switch_goose(force_heartbeat=True)

    def toggle_sv(self):
        if not SCAPY_AVAILABLE:
            self.log_alarm("[SV 9-2LE] Scapy/Npcap não disponível nesta sessão para envio Layer 2.\n")
            return
        with self.sv_lock:
            self.sv_running = not self.sv_running
            sv_on = self.sv_running
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        if sv_on:
            self.btn_sv_toggle.configure(text="SV: ON", fg_color="#1b8a4b", hover_color="#146c3a")
            msg = f"[{ts}] [SV 9-2LE] Emissão Sampled Values iniciada ({self.sv_id} | EtherType 0x88BA) na placa '{self.interface_selecionada.get()}'.\n"
        else:
            self.btn_sv_toggle.configure(text="SV: OFF", fg_color="#37474f", hover_color="#455a64")
            msg = f"[{ts}] [SV 9-2LE] Emissão Sampled Values interrompida.\n"
        self.log_alarm(msg)
        self.log_soe(msg)

    def _build_sv_frame(self, src_mac, smp_cnt, phase_rad, v_peak_v, i_peak_a):
        ia = int(i_peak_a * math.sin(phase_rad))
        ib = int(i_peak_a * math.sin(phase_rad - 2.0 * math.pi / 3.0))
        ic = int(i_peak_a * math.sin(phase_rad + 2.0 * math.pi / 3.0))
        in_val = ia + ib + ic

        va = int(v_peak_v * math.sin(phase_rad))
        vb = int(v_peak_v * math.sin(phase_rad - 2.0 * math.pi / 3.0))
        vc = int(v_peak_v * math.sin(phase_rad + 2.0 * math.pi / 3.0))
        vn = va + vb + vc

        quality = b'\x00\x00\x00\x00'
        seq_data = b""
        for ch in (ia, ib, ic, in_val, va, vb, vc, vn):
            seq_data += int(ch).to_bytes(4, 'big', signed=True) + quality

        sv_id_tlv = self._ber_tlv(b'\x80', self.sv_id.encode('ascii'))
        smp_cnt_tlv = self._ber_tlv(b'\x82', int(smp_cnt & 0xFFFF).to_bytes(2, 'big'))
        conf_rev_tlv = self._ber_tlv(b'\x83', b'\x01')
        smp_synch_tlv = self._ber_tlv(b'\x85', b'\x01')
        seq_data_tlv = self._ber_tlv(b'\x87', seq_data)

        asdu = self._ber_tlv(b'\x30', sv_id_tlv + smp_cnt_tlv + conf_rev_tlv + smp_synch_tlv + seq_data_tlv)
        no_asdu_tlv = self._ber_tlv(b'\x80', b'\x01')
        seq_asdu_tlv = self._ber_tlv(b'\xA2', asdu)
        sav_pdu = self._ber_tlv(b'\x60', no_asdu_tlv + seq_asdu_tlv)

        pdu_len = len(sav_pdu) + 8
        sv_header = b'\x40\x00' + pdu_len.to_bytes(2, 'big') + b'\x00\x00\x00\x00'
        return Ether(src=src_mac, dst=SV_MULTICAST_MAC, type=0x88BA) / Raw(load=sv_header + sav_pdu)

    def _loop_sampled_values(self):
        batch_samples = 48
        batch_interval = batch_samples / 4800.0
        while self.running:
            t_start = time.perf_counter()
            with self.sv_lock:
                sv_on = self.sv_running
            if sv_on and SCAPY_AVAILABLE:
                iface = _resolve_scapy_iface(self._selected_iface_name)
                if iface:
                    try:
                        src_mac = self._get_source_mac(iface)
                        with self.state_lock:
                            freq = max(0.0, float(self.freq_hz))
                            v_rms = float(self.transf_status["voltage"]) * 1000.0 / math.sqrt(3.0)
                            i_rms = float(self.transf_status["current"])
                        v_peak = v_rms * math.sqrt(2.0)
                        i_peak = i_rms * math.sqrt(2.0)

                        frames = []
                        with self.sv_lock:
                            for _ in range(batch_samples):
                                omega = 2.0 * math.pi * freq
                                dt = 1.0 / 4800.0
                                self.phase_angle = (self.phase_angle + omega * dt) % (2.0 * math.pi)
                                frames.append(self._build_sv_frame(src_mac, self.sv_smp_cnt, self.phase_angle, v_peak, i_peak))
                                self.sv_smp_cnt = (self.sv_smp_cnt + 1) % 4800

                        if SENDPFAST_AVAILABLE and _scapy_sendpfast is not None:
                            _scapy_sendpfast(frames, iface=iface, parse_results=False)
                        else:
                            sendp(frames, iface=iface, verbose=False)
                    except Exception as exc:
                        self._report_protocol_error("SV", exc)

            elapsed = time.perf_counter() - t_start
            sleep_time = max(0.002, batch_interval - elapsed)
            time.sleep(sleep_time)

    def toggle_mms(self):
        with self.mms_lock:
            is_on = self.mms_running
        if is_on:
            self.stop_mms_server()
            self.btn_mms_toggle.configure(text="MMS: OFF", fg_color="#37474f", hover_color="#455a64")
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            self.log_alarm(f"[{ts}] [MMS] Servidor IEC 61850 MMS encerrado.\n")
        else:
            threading.Thread(target=self._toggle_mms_on_worker, daemon=True).start()

    def _toggle_mms_on_worker(self):
        self.start_mms_server()
        with self.mms_lock:
            is_on = self.mms_running
        if is_on:
            self._ui_call(self.btn_mms_toggle.configure, text="MMS: ON", fg_color="#1b8a4b", hover_color="#146c3a")

    def _stream_c_mms_output(self, proc):
        try:
            if proc.stdout is None:
                return
            for line in proc.stdout:
                if not self.running:
                    break
                text = line.strip()
                if not text:
                    continue
                if "porta=" in text:
                    try:
                        port_part = text.split("porta=", 1)[1].split(")", 1)[0].strip().rstrip(".,; ")
                        active_port = int(port_part)
                        if 1 <= active_port <= 65535:
                            with self.mms_lock:
                                self.mms_port_active = active_port
                                self.mms_running = True
                                if "bind=" in text:
                                    self.mms_bind_ip = text.split("bind=", 1)[1].split(",", 1)[0].strip()
                    except (ValueError, IndexError):
                        pass
                    self._ui_call(self.update_mms_badge)
                    self._ui_call(self.refresh_nodes_tree)
                    # Reexporta com a porta real (102 ou fallback 10102).
                    self._ui_call(self.export_current_scl)
                elif "Falha ao iniciar IedServer" in text:
                    with self.mms_lock:
                        self.mms_last_error = text
                    self._ui_call(self.update_mms_badge)
        except Exception:
            pass

    def _start_c_mms_process(self, bind_ip: str) -> bool:
        exe_path = resolve_c_mms_exe_path()
        if not os.path.isfile(exe_path):
            return False
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.Popen(
                [exe_path, bind_ip],
                cwd=os.path.dirname(exe_path) or None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding=("mbcs" if os.name == "nt" else "utf-8"),
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            time.sleep(0.35)
            exit_code = proc.poll()
            if exit_code is not None:
                output = ""
                try:
                    if proc.stdout is not None:
                        output = proc.stdout.read().strip()
                except Exception:
                    pass
                with self.mms_lock:
                    self.mms_last_error = output or f"O servidor MMS C encerrou durante a inicialização (código {exit_code})."
                return False

            with self.mms_lock:
                self._c_mms_proc = proc
                self.mms_bind_ip = bind_ip
                self.mms_port_active = 102
                self.mms_last_error = ""
                self.mms_running = True

            self._c_mms_log_thread = threading.Thread(
                target=self._stream_c_mms_output, args=(proc,), daemon=True
            )
            self._c_mms_log_thread.start()
            self.send_udp_state_to_c()
            return True
        except Exception:
            return False

    def start_mms_server(self, preferred_ip=None):
        with self.mms_lock:
            if self.mms_running:
                self._ui_call(self.update_mms_badge)
                return

            iface = self._selected_iface_name
            requested_ip = preferred_ip if preferred_ip is not None else self.mms_ip_entry_value.get()

        try:
            target_ip = self._validate_mms_bind_ip(iface, requested_ip)
        except ValueError as exc:
            with self.mms_lock:
                self.mms_running = False
                self.mms_port_active = None
                self.mms_bind_ip = None
                self.mms_last_error = str(exc)
            self._ui_call(self.update_mms_badge)
            self._ui_call(self.log_alarm, f"[MMS] {exc}\n")
            return

        if not self._start_c_mms_process(target_ip):
            exe_path = resolve_c_mms_exe_path()
            detail = f"Não foi possível iniciar {C_MMS_EXE_NAME}"
            if not exe_path:
                detail += ": executável não encontrado no pacote, na pasta do projeto ou em build_mms."
            else:
                detail += f": {exe_path}. Verifique as DLLs e a saída do processo."
            with self.mms_lock:
                self.mms_running = False
                self.mms_port_active = None
                self.mms_bind_ip = None
                self.mms_last_error = detail
            self._ui_call(self.update_mms_badge)
            self._ui_call(self.refresh_nodes_tree)
            self._ui_call(self.log_alarm, f"[MMS] {detail}\n")
            return

        self._ui_call(self.update_mms_badge)
        self._ui_call(self.refresh_nodes_tree)
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._ui_call(
            self.log_soe,
            f"[{ts}] [MMS] Servidor C/libiec61850 iniciado em {target_ip}:102 (UDP loopback {UDP_C_SERVER_PORT}/{UDP_PY_CMD_PORT}).\n",
        )

    def stop_mms_server(self):
        with self.mms_lock:
            self.mms_running = False
            self.mms_port_active = None
            self.mms_bind_ip = None
            proc = self._c_mms_proc
            self._c_mms_proc = None
            if self._mms_sock is not None:
                try:
                    self._mms_sock.close()
                except Exception:
                    pass
                self._mms_sock = None

        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        self._ui_call(self.update_mms_badge)
        self._ui_call(self.refresh_nodes_tree)

    def _encode_ber_len(self, length: int) -> bytes:
        if length < 0x80:
            return bytes([length])
        if length < 0x100:
            return bytes([0x81, length])
        return bytes([0x82, (length >> 8) & 0xFF, length & 0xFF])

    def _ber_tlv(self, tag, value: bytes) -> bytes:
        if isinstance(tag, int):
            if not 0 <= tag <= 0xFF:
                raise ValueError(f"Tag BER fora do intervalo de um octeto: {tag}")
            tag_bytes = bytes((tag,))
        elif isinstance(tag, (bytes, bytearray)) and len(tag) == 1:
            tag_bytes = bytes(tag)
        else:
            raise TypeError("A tag BER deve ser um inteiro de 0 a 255 ou bytes de um octeto")
        if not isinstance(value, (bytes, bytearray)):
            raise TypeError("O valor BER deve ser bytes")
        value = bytes(value)
        return tag_bytes + self._encode_ber_len(len(value)) + value

    def execute_command(self, bay_id, should_close):
        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        with self.state_lock:
            allowed, reason = self._check_cilo_interlock(bay_id, should_close)
            if not allowed:
                msg = f"[{timestamp}] INTERTRAVAMENTO CILO: {reason}\n"
                if hasattr(self, "lbl_cilo_feedback"):
                    self.lbl_cilo_feedback.configure(text=f"BLOQUEIO CILO ({bay_id}): {reason}", text_color="#ff5252")
                self.log_alarm(msg)
                self.log_soe(msg)
                return

            bay = self.bay_status[bay_id]
            bay["closed"] = should_close
            status_str = "FECHADO" if should_close else "ABERTO"
            for p in bay["poles"]:
                bay["poles"][p] = should_close
            bay["discrepancy"] = False
            bay["latency"] = round(random.uniform(2.8, 3.6), 1)
            bay_name = bay["name"]
            bay_latency = bay["latency"]

            self._recalc_electrical_state()

        if hasattr(self, "lbl_cilo_feedback"):
            self.lbl_cilo_feedback.configure(
                text=f"CILO OK: {bay_name} comutado para {status_str} sem violação de intertravamento.",
                text_color="#00ff00"
            )

        self.draw_mimic_diagram()
        self.update_control_buttons_visual()
        self.refresh_nodes_tree()

        self.enviar_pacote_goose(evento=f"POS_{bay_id}", status=status_str)
        self.send_udp_state_to_c()

        msg = f"[{timestamp}] COMANDO: {bay_name} comutado para {status_str} | Latência GOOSE/MMS: {bay_latency}ms.\n"
        self.log_alarm(msg)
        self.log_soe(msg)

    def trigger_pole_discrepancy(self):
        with self.state_lock:
            bay = self.bay_status["52L1"]
            bay["poles"]["A"] = True
            bay["poles"]["B"] = False
            bay["poles"]["C"] = True
            bay["discrepancy"] = True
            bay["latency"] = 11.4

        self.draw_mimic_diagram()
        self.update_control_buttons_visual()
        self.refresh_nodes_tree()

        self.enviar_pacote_goose(evento="DISCREPANCIA_POLOS_52L1", status="ALERTA")
        self.send_udp_state_to_c()

        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{timestamp}] ALARME CRÍTICO: Discrepância de Polos no Disjuntor 52L1 (Fase B aberta em desacordo) [230kV]!\n"
        self.status_box.configure(text="ESTADO: ALARME DE DISCREPÂNCIA DE POLOS", text_color="#e74c3c")
        self.log_alarm(msg)
        self.log_soe(msg)

    def simulate_ansi25_failure(self):
        with self.state_lock:
            self.sync_check["transfer_voltage_kv"] = 200.0
            self.sync_check["transfer_frequency_hz"] = 59.50
            self.sync_check["transfer_phase_deg"] = 30.0
            _sync_ok, reason = self._check_ansi25_sync()

        self.lbl_prot_status.configure(text="ANSI 25: BLOQUEIO DE SINCRONISMO ATIVO", text_color="#e74c3c")
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{ts}] [ANSI 25] Teste de falta de sincronismo aplicado. Fechamento em paralelo bloqueado: {reason}\n"
        self.log_alarm(msg)
        self.log_soe(msg)
        self.log_prot(msg)
        if hasattr(self, "lbl_cilo_feedback"):
            self.lbl_cilo_feedback.configure(text="ANSI 25 BLOQUEANDO: fontes fora de sincronismo.", text_color="#ff5252")

    def reset_ansi25(self):
        with self.state_lock:
            self.sync_check["line_voltage_kv"] = 230.0
            self.sync_check["transfer_voltage_kv"] = 230.0
            self.sync_check["transfer_frequency_hz"] = 60.0
            self.sync_check["line_phase_deg"] = 0.0
            self.sync_check["transfer_phase_deg"] = 0.0
            sync_ok, reason = self._check_ansi25_sync()

        if sync_ok:
            status_text = "ANSI 25: PERMISSIVO DE SINCRONISMO DISPONÍVEL"
            status_color = "#00ff00"
            result_text = "Condições de sincronismo normalizadas; permissivo disponível."
        else:
            status_text = "ANSI 25: BLOQUEIO DE SINCRONISMO ATIVO"
            status_color = "#e74c3c"
            result_text = f"Permissivo ainda bloqueado: {reason}"
        self.lbl_prot_status.configure(text=status_text, text_color=status_color)
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{ts}] [ANSI 25] {result_text}\n"
        self.log_alarm(msg)
        self.log_soe(msg)
        self.log_prot(msg)
        if hasattr(self, "lbl_cilo_feedback"):
            self.lbl_cilo_feedback.configure(text="ANSI 25 OK: permissivo de sincronismo disponível.", text_color="#00ff00")

    def simulate_ansi_trip(self, ansi_code, description):
        if str(ansi_code).strip() == "25":
            self.simulate_ansi25_failure()
            return

        with self.state_lock:
            self.transf_status["current"] = 0.0
            self.transf_status["voltage"] = 0.0
            self.transf_status["latency"] = 1.9

            self.bay_status["52L1"]["closed"] = False
            for p in self.bay_status["52L1"]["poles"]:
                self.bay_status["52L1"]["poles"][p] = False
            self.bay_status["52L1"]["discrepancy"] = False
            self.bay_status["52L1"]["current"] = 0.0

        self.lbl_prot_status.configure(text=f"TRIP ATUADO: ANSI {ansi_code} ({description})!", text_color="#e74c3c")
        self.draw_mimic_diagram()
        self.update_control_buttons_visual()
        self.refresh_nodes_tree()

        self.enviar_pacote_goose(evento=f"TRIP_ANSI_{ansi_code}", status="ATIVO")
        self.send_udp_state_to_c()

        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{timestamp}] PROTEÇÃO: Atuação da Função ANSI [{ansi_code} - {description}] | Disjuntor 52L1 Aberto por GOOSE (Corrente e Tensão Zeradas).\n"
        self.log_alarm(msg)
        self.log_soe(msg)
        self.log_prot(f"[{timestamp}] TRIP ANSI {ansi_code} ({description}) | GOOSE Trip Enviado (Latência: 1.9ms).\n")

    def reset_patio(self):
        with self.state_lock:
            self.bay_status["52L1"]["closed"] = True
            self.bay_status["52L2"]["closed"] = False
            self.bay_status["89BP"]["closed"] = False
            self.bay_status["89T1"]["closed"] = False
            for b in self.bay_status.values():
                for p in b["poles"]:
                    b["poles"][p] = b["closed"]
                b["discrepancy"] = False
                b["latency"] = round(random.uniform(2.8, 3.4), 1)

            self.transf_status["current"] = 180.0
            self.transf_status["voltage"] = 230.0
            self.transf_status["latency"] = 3.0
            self.freq_override_active = False
            self.freq_target_hz = 60.0
            self.freq_hz = 60.0
            self.prot_81["81U_tripped"] = False
            self.prot_81["81O_tripped"] = False
            self.prot_81["81U_timer"] = 0.0
            self.prot_81["81O_timer"] = 0.0
            self.sync_check["line_voltage_kv"] = 230.0
            self.sync_check["transfer_voltage_kv"] = 230.0
            self.sync_check["transfer_frequency_hz"] = 60.0
            self.sync_check["line_phase_deg"] = 0.0
            self.sync_check["transfer_phase_deg"] = 0.0
            self._recalc_electrical_state()

        if hasattr(self, "slider_freq"):
            self.slider_freq.set(60.0)
        if hasattr(self, "lbl_freq_val"):
            self.lbl_freq_val.configure(text="60.00 Hz (Nominal)", text_color="#00ff00")

        self.lbl_prot_status.configure(text="Relés ANSI (50/51, 21, 87T, 67, 25, 59, 81U, 81O): OPERANDO DENTRO DOS LIMITES", text_color="#00ff00")
        status_txt = "ESTADO: NORMAL (GOOSE + MMS | VM Bridge Npcap)" if SCAPY_AVAILABLE else "ESTADO: NORMAL (Simulação + MMS)"
        self.status_box.configure(text=status_txt, text_color="#00ff00")
        self.draw_mimic_diagram()
        self.update_control_buttons_visual()
        self.refresh_nodes_tree()

        self.enviar_pacote_goose(evento="RESTABELECIMENTO_PATIO", status="NORMAL")
        self.send_udp_state_to_c()

        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        msg = f"[{timestamp}] INFO: Subestação de 230kV restabelecida aos parâmetros nominais.\n"
        self.log_alarm(msg)
        self.log_soe(msg)

    def log_alarm(self, text):
        self.alarm_box.configure(state="normal")
        self.alarm_box.insert("end", text)
        self.alarm_box.see("end")
        self.alarm_box.configure(state="disabled")

    def log_soe(self, text):
        self.soe_box.configure(state="normal")
        self.soe_box.insert("end", text)
        self.soe_box.see("end")
        self.soe_box.configure(state="disabled")

    def log_prot(self, text):
        self.prot_log_box.configure(state="normal")
        self.prot_log_box.insert("end", text)
        self.prot_log_box.see("end")
        self.prot_log_box.configure(state="disabled")

    def ack_alarms(self):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_alarm(f"[{timestamp}] OPERADOR: Alarmes reconhecidos (ACK).\n")

    def toggle_pause_trend(self):
        self.is_paused = not self.is_paused
        if self.is_paused:
            self.btn_pause_trend.configure(text="Retomar Gráfico", fg_color="#2980b9")
            self.log_alarm("[ANÁLISE SAGE] Gráfico congelado. Use os botões '◀ Histórico / Histórico ▶' ou a barra de ferramentas inferior para navegar livremente no tempo.\n")
        else:
            self.view_start = self.buffer_size - self.window_size
            self.ax1.set_xlim(self.view_start, self.view_start + self.window_size)
            self.btn_pause_trend.configure(text="Pausar / Analisar", fg_color="#1f6aa5")
            self.log_alarm("[ANÁLISE SAGE] Gráfico retomado em tempo real.\n")

    def update_telemetry(self):
        if not self.running:
            return

        self.update_mms_badge()
        self._drain_protocol_errors()

        with self.state_lock:
            energized = self.is_bay_energized()
            has_v = self.has_any_voltage_reference()
            base_curr = self.transf_status["current"]
            base_volt = self.transf_status["voltage"]
            override_on = self.freq_override_active
            target_f = self.freq_target_hz

        if energized:
            curr_val = base_curr + random.uniform(-2, 2)
            volt_val = base_volt + random.uniform(-0.05, 0.05)
        else:
            curr_val = 0.0
            volt_val = 0.0

        if not has_v:
            next_freq = 0.0
        elif override_on:
            next_freq = round(target_f + random.uniform(-0.01, 0.01), 3)
        else:
            next_freq = round(60.0 + random.uniform(-0.02, 0.02), 3)

        with self.state_lock:
            self.freq_hz = next_freq

        self._evaluate_ansi_81(1.0)

        with self.state_lock:
            freq_final = self.freq_hz

        if str(self.tabview.get()) == "Diagrama Unifilar":
            self.draw_mimic_diagram()
        else:
            self.refresh_measurements_panel()

        self.y_curr.pop(0)
        self.y_curr.append(curr_val)

        self.y_volt.pop(0)
        self.y_volt.append(volt_val)

        self.y_freq.pop(0)
        self.y_freq.append(freq_final)

        self.refresh_nodes_tree()

        if not self.is_paused:
            self.view_start = self.buffer_size - self.window_size
            self.line1.set_ydata(self.y_curr)
            self.line2.set_ydata(self.y_volt)
            self.line3.set_ydata(self.y_freq)

            self.ax1.relim()
            self.ax1.autoscale_view()
            self.ax2.relim()
            self.ax2.autoscale_view()
            self.ax1.set_xlim(self.view_start, self.view_start + self.window_size)

            self.canvas.draw()

        self.send_udp_state_to_c()
        self.after(1000, self.update_telemetry)


if __name__ == "__main__":
    app = SubstationSCADAApp()
    app.mainloop()