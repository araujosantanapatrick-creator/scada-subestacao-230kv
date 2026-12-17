import json
import os
import re
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from typing import Callable, Optional

import customtkinter as ctk

GOOSE_SUB_EXE_NAME = "goose_subscriber.exe"
DEFAULT_INTERFACE = ""
DEFAULT_GOCB_REF = ""
DEFAULT_DATASET_REF = ""
DEFAULT_APP_ID = "any"
DEFAULT_DST_MAC = "any"
GOOSE_GO_ID = ""
DEFAULT_UDP_HOST = "127.0.0.1"
DEFAULT_UDP_PORT = 50104
LEGACY_FALLBACK_EXE_PATH = r"C:\SCADA_230kV_GOOSE_SUB\goose_subscriber.exe"
TSHARK_PATH = r"C:\Program Files\Wireshark\tshark.exe"


def resolve_goose_subscriber_exe_path() -> str:
    candidates = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(os.path.join(meipass, GOOSE_SUB_EXE_NAME))
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if exe_dir:
            candidates.append(os.path.join(exe_dir, GOOSE_SUB_EXE_NAME))
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        candidates.extend((
            os.path.join(script_dir, GOOSE_SUB_EXE_NAME),
            os.path.join(script_dir, "build_goose", GOOSE_SUB_EXE_NAME),
            os.path.join(script_dir, "build_goose_sub", GOOSE_SUB_EXE_NAME),
            os.path.join(script_dir, "build_mms", GOOSE_SUB_EXE_NAME),
        ))
    candidates.append(LEGACY_FALLBACK_EXE_PATH)
    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    return candidates[0] if candidates else LEGACY_FALLBACK_EXE_PATH


def resolve_tshark_path() -> str:
    """Localiza o TShark empacotado ou uma instalação existente do Wireshark."""
    candidates = []
    env_path = os.environ.get("SCADA_TSHARK_PATH", "").strip()
    if env_path:
        candidates.append(env_path)
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(os.path.join(meipass, "wireshark", "tshark.exe"))
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if exe_dir:
            candidates.append(os.path.join(exe_dir, "wireshark", "tshark.exe"))
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(script_dir, "wireshark", "tshark.exe"))
    candidates.append(TSHARK_PATH)
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    candidates.append(os.path.join(program_files, "Wireshark", "tshark.exe"))
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return os.path.abspath(candidates[0]) if candidates else TSHARK_PATH


DEFAULT_EXE_PATH = resolve_goose_subscriber_exe_path()


class GooseSubscriberModule:
    def __init__(
        self,
        parent: Optional[tk.Misc] = None,
        exe_path: Optional[str] = None,
        interface: str = DEFAULT_INTERFACE,
        gocb_ref: str = DEFAULT_GOCB_REF,
        app_id: str = DEFAULT_APP_ID,
        dst_mac: str = DEFAULT_DST_MAC,
        go_id: str = GOOSE_GO_ID,
        dataset_ref: str = DEFAULT_DATASET_REF,
        udp_host: str = DEFAULT_UDP_HOST,
        udp_port: int = DEFAULT_UDP_PORT,
        on_event: Optional[Callable[[dict], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ):
        self.parent = parent
        self.exe_path = exe_path or resolve_goose_subscriber_exe_path()
        self.interface = interface
        self.gocb_ref = gocb_ref
        self.app_id = app_id
        self.dst_mac = dst_mac
        self.go_id = go_id
        self.dataset_ref = dataset_ref
        # Em Wi-Fi com VMware Bridge, quadros da VM podem usar o MAC do host.
        # Portanto, a captura própria fica habilitada por padrão.
        self.capture_own = True
        self.udp_host = udp_host
        self.udp_port = udp_port
        self.on_event = on_event
        self.on_log = on_log
        self.app = None
        self._proc: Optional[subprocess.Popen] = None
        self._stop_event = threading.Event()
        self._udp_ready_event = threading.Event()
        self._udp_bind_error: Optional[str] = None
        self._stdout_thread: Optional[threading.Thread] = None
        self._udp_thread: Optional[threading.Thread] = None
        self._udp_sock: Optional[socket.socket] = None
        self._sock_lock = threading.Lock()
        self.event_queue: "queue.Queue[dict]" = queue.Queue()
        self._var_iface: Optional[tk.StringVar] = None
        self._var_gocb: Optional[tk.StringVar] = None
        self._var_appid: Optional[tk.StringVar] = None
        self._var_mac: Optional[tk.StringVar] = None
        self._var_goid: Optional[tk.StringVar] = None
        self._var_ds: Optional[tk.StringVar] = None
        self._var_host: Optional[tk.StringVar] = None
        self._var_port: Optional[tk.StringVar] = None
        self._var_capture_own: Optional[tk.BooleanVar] = None
        self._lbl_status: Optional[ctk.CTkLabel] = None
        self._txt_log: Optional[ctk.CTkTextbox] = None

    def _emit_log(self, msg: str) -> None:
        line = msg.rstrip("\r\n")
        if self._txt_log is not None:
            try:
                self._txt_log.after(0, self._append_text_widget, line)
            except Exception:
                pass
        if self.on_log:
            self.on_log(line)
        elif self._txt_log is None:
            print(line, flush=True)

    def _append_text_widget(self, line: str) -> None:
        if self._txt_log is None:
            return
        try:
            self._txt_log.configure(state="normal")
            self._txt_log.insert("end", line + "\n")
            self._txt_log.see("end")
            self._txt_log.configure(state="disabled")
        except Exception:
            pass

    def _set_status_label(self, text: str, running: Optional[bool] = None) -> None:
        if self._lbl_status is not None:
            try:
                def _apply():
                    if self._lbl_status is None:
                        return
                    kwargs = {"text": text}
                    if running is True:
                        kwargs["text_color"] = "#00e676"
                    elif running is False:
                        kwargs["text_color"] = "#ff5252"
                    else:
                        kwargs["text_color"] = "#ffb74d"
                    self._lbl_status.configure(**kwargs)
                self._lbl_status.after(0, _apply)
            except Exception:
                pass

    def build_tab(self, parent: Optional[tk.Misc] = None) -> Optional[tk.Widget]:
        target = parent if parent is not None else self.parent
        if target is None:
            return None
        self.parent = target
        self._var_iface = tk.StringVar(value=self.interface)
        self._var_gocb = tk.StringVar(value=self.gocb_ref)
        self._var_appid = tk.StringVar(value=self.app_id)
        self._var_mac = tk.StringVar(value=self.dst_mac)
        self._var_goid = tk.StringVar(value=self.go_id)
        self._var_ds = tk.StringVar(value=self.dataset_ref)
        self._var_host = tk.StringVar(value=self.udp_host)
        self._var_port = tk.StringVar(value=str(self.udp_port))
        self._var_capture_own = tk.BooleanVar(value=True)
        container = ctk.CTkFrame(target, fg_color="#000000", corner_radius=0)
        container.pack(fill="both", expand=True, padx=6, pady=6)
        container.grid_rowconfigure(2, weight=1)
        container.grid_columnconfigure(0, weight=1)
        params = ctk.CTkFrame(container, fg_color="#141414", border_width=1, border_color="#2b3a4a", corner_radius=8)
        params.grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 8))
        params.grid_columnconfigure(1, weight=1)
        params.grid_columnconfigure(3, weight=1)
        ctk.CTkLabel(
            params,
            text="PARÂMETROS DO ASSINANTE GOOSE (IEC 61850 — L2: vazio/any = qualquer)",
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color="#64b5f6",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=12, pady=(8, 6))
        entry_style = {
            "fg_color": "#0a0d12",
            "border_color": "#334155",
            "text_color": "#e2e8f0",
            "font": ctk.CTkFont(family="Consolas", size=11),
            "height": 30,
        }
        label_style = {"font": ctk.CTkFont(family="Consolas", size=11, weight="bold"), "text_color": "#cbd5e1"}
        iface_vals = self._discover_bridge_interfaces()
        if self._var_iface is not None and not self._var_iface.get().strip():
            preferred = ""
            app_iface = getattr(self.app, "interface_selecionada", None) if self.app is not None else None
            if app_iface is not None:
                try:
                    preferred = str(app_iface.get()).strip()
                except Exception:
                    preferred = ""
            self._var_iface.set(preferred if preferred in iface_vals else (iface_vals[1] if len(iface_vals) > 1 else "auto"))
        ctk.CTkLabel(params, text="Interface Npcap (mesma L2):", **label_style).grid(row=1, column=0, sticky="w", padx=(12, 6), pady=4)
        iface_cell = ctk.CTkFrame(params, fg_color="transparent")
        iface_cell.grid(row=1, column=1, sticky="ew", padx=4, pady=4)
        iface_cell.grid_columnconfigure(0, weight=1)
        self._combo_iface = ctk.CTkComboBox(
            iface_cell,
            variable=self._var_iface,
            values=iface_vals,
            fg_color="#0a0d12",
            border_color="#334155",
            button_color="#1e293b",
            button_hover_color="#334155",
            dropdown_fg_color="#0f172a",
            text_color="#e2e8f0",
            font=ctk.CTkFont(family="Consolas", size=11),
            height=30,
        )
        self._combo_iface.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(iface_cell, text="⟳", width=30, height=30, fg_color="#1e293b", hover_color="#334155", command=self._refresh_bridge_interfaces).grid(row=0, column=1)
        ctk.CTkLabel(params, text="APPID (any = qualquer):", **label_style).grid(row=1, column=2, sticky="w", padx=(12, 6), pady=4)
        ctk.CTkEntry(params, textvariable=self._var_appid, **entry_style).grid(row=1, column=3, sticky="ew", padx=(4, 12), pady=4)
        ctk.CTkLabel(params, text="GoCB Ref (vazio = qualquer):", **label_style).grid(row=2, column=0, sticky="w", padx=(12, 6), pady=4)
        ctk.CTkEntry(params, textvariable=self._var_gocb, **entry_style).grid(row=2, column=1, sticky="ew", padx=4, pady=4)
        ctk.CTkLabel(params, text="MAC Destino (any = qualquer):", **label_style).grid(row=2, column=2, sticky="w", padx=(12, 6), pady=4)
        ctk.CTkEntry(params, textvariable=self._var_mac, **entry_style).grid(row=2, column=3, sticky="ew", padx=(4, 12), pady=4)
        ctk.CTkLabel(params, text="DataSet (vazio = qualquer):", **label_style).grid(row=3, column=0, sticky="w", padx=(12, 6), pady=4)
        ctk.CTkEntry(params, textvariable=self._var_ds, **entry_style).grid(row=3, column=1, sticky="ew", padx=4, pady=4)
        ctk.CTkLabel(params, text="goID (vazio = qualquer):", **label_style).grid(row=3, column=2, sticky="w", padx=(12, 6), pady=4)
        ctk.CTkEntry(params, textvariable=self._var_goid, **entry_style).grid(row=3, column=3, sticky="ew", padx=(4, 12), pady=4)
        udp_row = ctk.CTkFrame(params, fg_color="transparent")
        udp_row.grid(row=4, column=0, columnspan=4, sticky="ew", padx=12, pady=(4, 10))
        ctk.CTkLabel(udp_row, text="UDP Host:", **label_style).pack(side="left", padx=(0, 6))
        ctk.CTkEntry(udp_row, textvariable=self._var_host, width=160, **entry_style).pack(side="left", padx=(0, 14))
        ctk.CTkLabel(udp_row, text="UDP Porta:", **label_style).pack(side="left", padx=(0, 6))
        ctk.CTkEntry(udp_row, textvariable=self._var_port, width=110, **entry_style).pack(side="left")
        ctk.CTkCheckBox(
            udp_row,
            text="Capturar quadros próprios",
            variable=self._var_capture_own,
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color="#cbd5e1",
            fg_color="#1565c0",
            hover_color="#0d47a1",
            border_color="#64748b",
            checkbox_width=18,
            checkbox_height=18,
        ).pack(side="left", padx=(18, 6))
        btns = ctk.CTkFrame(container, fg_color="#141414", border_width=1, border_color="#242933", corner_radius=8)
        btns.grid(row=1, column=0, sticky="ew", padx=4, pady=(0, 8))
        ctk.CTkButton(btns, text="Iniciar Assinante", fg_color="#1b8a4b", hover_color="#146c3a", font=ctk.CTkFont(size=11, weight="bold"), height=32, command=self._on_btn_start).pack(side="left", padx=(10, 6), pady=8)
        ctk.CTkButton(btns, text="Parar Assinante", fg_color="#c62828", hover_color="#9e1c1c", font=ctk.CTkFont(size=11, weight="bold"), height=32, command=self._on_btn_stop).pack(side="left", padx=6, pady=8)
        ctk.CTkButton(btns, text="Iniciar Publicador dsBay", fg_color="#1565c0", hover_color="#0d47a1", font=ctk.CTkFont(size=11, weight="bold"), height=32, command=self._on_btn_start_dsbay_publisher).pack(side="left", padx=(6, 6), pady=8)
        ctk.CTkButton(btns, text="Parar Publicador dsBay", fg_color="#8e2424", hover_color="#651919", font=ctk.CTkFont(size=11, weight="bold"), height=32, command=self._on_btn_stop_dsbay_publisher).pack(side="left", padx=6, pady=8)
        ctk.CTkButton(btns, text="Limpar Log", fg_color="#37474f", hover_color="#455a64", font=ctk.CTkFont(size=11, weight="bold"), height=32, command=self._on_btn_clear).pack(side="left", padx=(6, 12), pady=8)
        self._lbl_status = ctk.CTkLabel(btns, text="Parado", font=ctk.CTkFont(family="Consolas", size=11, weight="bold"), text_color="#ffb74d")
        self._lbl_status.pack(side="left", padx=4, pady=8)
        log_frame = ctk.CTkFrame(container, fg_color="#141414", border_width=1, border_color="#2b3a4a", corner_radius=8)
        log_frame.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 2))
        log_frame.grid_rowconfigure(1, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(log_frame, text="LOG DO ASSINANTE & EVENTOS GOOSE", font=ctk.CTkFont(family="Consolas", size=11, weight="bold"), text_color="#64b5f6").grid(row=0, column=0, sticky="w", padx=12, pady=(8, 4))
        self._txt_log = ctk.CTkTextbox(
            log_frame,
            fg_color="#000000",
            text_color="#e2e8f0",
            border_color="#222d38",
            border_width=1,
            font=ctk.CTkFont(family="Consolas", size=11),
            wrap="none",
        )
        self._txt_log.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self._txt_log.configure(state="disabled")
        return container

    def _discover_bridge_interfaces(self):
        names = []
        target_app = getattr(self, "app", None) or getattr(self, "_app", None) or getattr(self, "parent", None)
        if target_app is not None:
            if hasattr(target_app, "discover_network_adapters"):
                try:
                    adapters = target_app.discover_network_adapters() or []
                    target_app.network_adapters = adapters
                    names = [item.get("name", "").strip() for item in adapters if item.get("name")]
                except Exception:
                    names = []
            if not names and hasattr(target_app, "lista_interfaces"):
                names = [
                    str(x).strip()
                    for x in (target_app.lista_interfaces or [])
                    if str(x).strip() and str(x).strip() != "Nenhuma interface encontrada"
                ]
        ordered = []
        for n in (["auto"] + names):
            if n and n not in ordered:
                ordered.append(n)
        return ordered or ["auto"]

    def _refresh_bridge_interfaces(self):
        vals = self._discover_bridge_interfaces()
        if hasattr(self, "_combo_iface") and self._combo_iface is not None:
            self._combo_iface.configure(values=vals)
        if self._var_iface is not None:
            cur = self._var_iface.get().strip()
            if not cur:
                preferred = vals[1] if len(vals) > 1 else "auto"
                self._var_iface.set(preferred)

    def _sync_params_from_ui(self) -> None:
        if self._var_iface is not None:
            raw_iface = self._var_iface.get().strip()
            if not raw_iface or raw_iface.lower() in ("auto", "any"):
                self.interface = ""
            elif self.app is not None:
                adp = None
                if hasattr(self.app, "_adapter_for_name"):
                    try:
                        adp = self.app._adapter_for_name(raw_iface)
                    except Exception:
                        adp = None
                if adp is None:
                    for item in (getattr(self.app, "network_adapters", []) or []):
                        aliases = (item.get("name", ""), item.get("description", ""))
                        if any(str(alias).strip().casefold() == raw_iface.casefold() for alias in aliases if alias):
                            adp = item
                            break
                # Preserve the Windows adapter name (e.g. Wi-Fi). The TShark
                # resolver maps it to the corresponding NPF device identifier.
                self.interface = str(adp.get("name") or raw_iface).strip() if adp else raw_iface
            else:
                self.interface = raw_iface
        if self._var_gocb is not None:
            self.gocb_ref = self._var_gocb.get().strip()
        if self._var_appid is not None:
            self.app_id = self._var_appid.get().strip() or DEFAULT_APP_ID
        if self._var_mac is not None:
            self.dst_mac = self._var_mac.get().strip() or DEFAULT_DST_MAC
        if self._var_goid is not None:
            self.go_id = self._var_goid.get().strip()
        if self._var_ds is not None:
            self.dataset_ref = self._var_ds.get().strip()
        if self._var_capture_own is not None:
            self.capture_own = bool(self._var_capture_own.get())
        if self._var_host is not None:
            self.udp_host = self._var_host.get().strip() or DEFAULT_UDP_HOST
        if self._var_port is not None:
            try:
                self.udp_port = int(self._var_port.get().strip())
            except ValueError:
                self.udp_port = DEFAULT_UDP_PORT

    def _on_btn_start(self) -> None:
        self._sync_params_from_ui()
        if self.start():
            scope = self.go_id or self.gocb_ref or f"MAC={self.dst_mac}"
            self._set_status_label(f"Em execução ({scope} -> {self.udp_host}:{self.udp_port})", running=True)
        else:
            self._set_status_label("Falha ao iniciar", running=False)

    def _on_btn_stop(self) -> None:
        self.stop()
        self._set_status_label("Parado", running=None)

    def _on_btn_start_dsbay_publisher(self) -> None:
        app = getattr(self, "app", None)
        if app is None or not hasattr(app, "start_dsbay_goose_publisher"):
            self._emit_log("[GOOSE dsBay] SCADA principal não conectado ao módulo.")
            return
        if app.start_dsbay_goose_publisher():
            self._emit_log("[GOOSE dsBay] Publicador iniciado (APPID 0x0001 / DataSet dsBay).")

    def _on_btn_stop_dsbay_publisher(self) -> None:
        app = getattr(self, "app", None)
        if app is not None and hasattr(app, "stop_dsbay_goose_publisher"):
            app.stop_dsbay_goose_publisher()
            self._emit_log("[GOOSE dsBay] Solicitação de parada enviada.")

    def _on_btn_clear(self) -> None:
        if self._txt_log is not None:
            self._txt_log.configure(state="normal")
            self._txt_log.delete("1.0", "end")
            self._txt_log.configure(state="disabled")

    def _close_udp_socket(self) -> None:
        with self._sock_lock:
            sock = self._udp_sock
            self._udp_sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _on_goose_event(self, event: dict) -> None:
        self.event_queue.put(event)
        if self.on_event:
            self.on_event(event)

    def _dispatch_event(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        if "goID" not in payload and "gocbRef" not in payload:
            return
        values_text = payload.get("values", "")
        values_structured = payload.get("valuesStructured")
        if not isinstance(values_structured, list):
            values_structured = [{"raw": values_text}] if values_text != "" else []
        event = {
            "protocol": payload.get("protocol", "GOOSE"),
            "gocbRef": payload.get("gocbRef", self.gocb_ref),
            "goID": payload.get("goID", ""),
            "dataSet": payload.get("dataSet", self.dataset_ref),
            "appId": payload.get("appId", self.app_id),
            "stNum": payload.get("stNum", 0),
            "sqNum": payload.get("sqNum", 0),
            "test": bool(payload.get("test", False)),
            "changed": bool(payload.get("changed", True)),
            "values": values_text,
            "valuesStructured": values_structured,
            "timestamp": time.time(),
        }
        self._on_goose_event(event)

    @staticmethod
    def _first_value(value):
        while isinstance(value, list) and value:
            value = value[0]
        return value

    @staticmethod
    def _to_int(value, default=0):
        value = GooseSubscriberModule._first_value(value)
        if value is None:
            return default
        text = str(value).strip()
        try:
            return int(text, 0)
        except (TypeError, ValueError):
            try:
                return int(text, 10)
            except (TypeError, ValueError):
                match = re.search(r"-?\d+", text)
                return int(match.group(0)) if match else default

    def _build_values_structured(self, pdu: dict) -> list:
        """Decodifica os membros de allData sem presumir uma única variante do JSON do Wireshark."""
        tree = pdu.get("goose.allData_tree")
        if tree is None:
            return []

        entries = []
        if isinstance(tree, list):
            entries = list(tree)
        elif isinstance(tree, dict):
            data_tree = tree.get("goose.Data_tree")
            data = tree.get("goose.Data")
            if isinstance(data_tree, list):
                entries = list(data_tree)
            elif isinstance(data_tree, dict):
                nested = data_tree.get("goose.Data_tree")
                nested_data = data_tree.get("goose.Data")
                if isinstance(nested, list):
                    entries = list(nested)
                elif isinstance(nested_data, list):
                    entries = list(nested_data)
                else:
                    repeated = {}
                    for key, value in data_tree.items():
                        if isinstance(value, list) and len(value) > 1:
                            repeated[key] = value
                    if repeated:
                        count = max(len(value) for value in repeated.values())
                        entries = [
                            {key: (values[index] if index < len(values) else None)
                             for key, values in repeated.items()}
                            for index in range(count)
                        ]
                    elif any(str(k).startswith("goose.") and k not in ("goose.Data", "goose.Data_tree") for k in data_tree):
                        entries = [data_tree]
            if not entries:
                if isinstance(data, list):
                    entries = list(data)
                elif isinstance(data, dict):
                    entries = [data]
                elif data is not None:
                    entries = [data]
            if not entries and any(str(k).startswith("goose.") for k in tree):
                entries = [tree]

        type_keys = (
            ("goose.bit_string", "Bit String"),
            ("goose.integer", "Integer"),
            ("goose.unsigned", "Unsigned"),
            ("goose.enumerated", "Enum"),
            ("goose.float_value", "Floating Point"),
            ("goose.float", "Floating Point"),
            ("goose.boolean", "Boolean"),
        )

        def find_typed(node):
            if isinstance(node, dict):
                for key, label in type_keys:
                    if key in node:
                        return label, self._first_value(node[key])
                for key in ("goose.Data_tree", "goose.Data", "goose.value"):
                    if key in node:
                        found = find_typed(node[key])
                        if found is not None:
                            return found
                for value in node.values():
                    found = find_typed(value)
                    if found is not None:
                        return found
            elif isinstance(node, list):
                for value in node:
                    found = find_typed(value)
                    if found is not None:
                        return found
            return None

        result = []
        for index, entry in enumerate(entries):
            found = find_typed(entry)
            if found is None:
                raw = self._first_value(entry)
                if isinstance(raw, dict):
                    raw = raw.get("goose.Data", raw.get("value"))
                if index <= 3:
                    data_type = "Bit String"
                elif index <= 6:
                    data_type = "Floating Point"
                else:
                    data_type = "Boolean"
                value = self._first_value(raw)
            else:
                data_type, value = found

            if index <= 3:
                if data_type not in ("Bit String", "Integer", "Unsigned", "Enum"):
                    # Dbpos pode ser apresentado pelo dissector como Data genérico.
                    data_type = "Bit String"
            elif index <= 6:
                data_type = "Floating Point"
                try:
                    value = float(value)
                except (TypeError, ValueError, OverflowError):
                    value = None
            else:
                data_type = "Boolean"
                if isinstance(value, bool):
                    pass
                elif isinstance(value, (int, float)):
                    value = bool(value) if value in (0, 1) else None
                else:
                    normalized = str(value).strip().lower()
                    if normalized in ("1", "true", "on", "ff", "01"):
                        value = True
                    elif normalized in ("0", "false", "off", "00"):
                        value = False
                    else:
                        value = None
            result.append({"dataType": data_type, "value": value})
        return result

    @staticmethod
    def _is_configured_subscription(app_id: int, gocb_ref: str, go_id: str) -> bool:
        """Valida APPID, GoCBRef e GoID das três assinaturas autorizadas."""
        allowed = {
            0x0001: ("gcb01", "DS_BAY_230KV"),
            0x0002: ("gcb89BP", "POS_89BP"),
            0x0003: ("gcb89T1", "POS_89T1"),
        }
        match = re.search(r"\$GO\$([^/$]+)$", str(gocb_ref or ""), re.IGNORECASE)
        if not match:
            return False
        expected = allowed.get(app_id)
        if expected is None:
            return False
        expected_gocb, expected_goid = expected
        return (
            match.group(1).lower() == expected_gocb.lower()
            and str(go_id or "").strip() == expected_goid
        )
    def _parse_tshark_json_dict(self, pacote: dict) -> None:
        if not isinstance(pacote, dict):
            return
        source = pacote.get("_source", {})
        layers = source.get("layers", {}) if isinstance(source, dict) else {}
        if not isinstance(layers, dict):
            return
        goose = layers.get("goose", {})
        if isinstance(goose, list):
            goose = self._first_value(goose)
        if not isinstance(goose, dict):
            return
        pdu = goose.get("goose.goosePdu_element", {})
        if isinstance(pdu, list):
            pdu = self._first_value(pdu)
        if not isinstance(pdu, dict):
            return

        app_id = self._to_int(goose.get("goose.appid", 0))
        gocb = self._first_value(pdu.get("goose.gocbRef", ""))
        go_id = self._first_value(pdu.get("goose.goID", ""))
        dataset = self._first_value(pdu.get("goose.datSet", ""))
        st_num = self._to_int(pdu.get("goose.stNum", 0))
        sq_num = self._to_int(pdu.get("goose.sqNum", 0))
        if not gocb and not go_id:
            return
        if not self._is_configured_subscription(app_id, str(gocb or ""), str(go_id or "")):
            return

        values_structured = self._build_values_structured(pdu)
        test_value = self._first_value(pdu.get("goose.test", False))
        if isinstance(test_value, str):
            test_flag = test_value.strip().lower() in ("1", "true", "yes", "on")
        else:
            test_flag = bool(test_value)
        payload = {
            "protocol": "GOOSE",
            "gocbRef": str(gocb or ""),
            "goID": str(go_id or ""),
            "dataSet": str(dataset or ""),
            "appId": app_id,
            "stNum": st_num,
            "sqNum": sq_num,
            "test": test_flag,
            "changed": True,
            "values": "",
            "valuesStructured": values_structured,
            "timestamp": time.time(),
        }
        if not values_structured:
            self._emit_log(f"[GOOSE-PARSE-WARN] {payload['goID'] or payload['gocbRef']}: allData sem membros decodificados.")
        else:
            self._emit_log(
                f"[GOOSE-RX] {payload['goID'] or payload['gocbRef']} "
                f"APPID=0x{app_id:04X} StNum={st_num} SqNum={sq_num} "
                f"membros={len(values_structured)}"
            )
        self._dispatch_event(payload)

    @staticmethod
    def _preserve_duplicate_json_keys(pairs):
        """Preserva chaves repetidas do JSON do TShark como listas ordenadas."""
        result = {}
        for key, value in pairs:
            if key in result:
                if not isinstance(result[key], list):
                    result[key] = [result[key]]
                result[key].append(value)
            else:
                result[key] = value
        return result

    def _parse_tshark_json(self, line: str) -> None:
        try:
            data = json.loads(line, object_pairs_hook=self._preserve_duplicate_json_keys)
        except json.JSONDecodeError:
            return
        if isinstance(data, list):
            for pacote in data:
                self._parse_tshark_json_dict(pacote)
        elif isinstance(data, dict):
            self._parse_tshark_json_dict(data)

    def _tshark_stdout_loop(self) -> None:
        """Consome o JSON contínuo do TShark e despacha cada pacote assim que completo."""
        assert self._proc is not None and self._proc.stdout is not None
        decoder = json.JSONDecoder(object_pairs_hook=self._preserve_duplicate_json_keys)
        buffer = ""
        array_mode = False

        try:
            for raw_line in iter(self._proc.stdout.readline, ""):
                if self._stop_event.is_set():
                    break
                if not raw_line:
                    continue

                buffer += raw_line

                while buffer:
                    buffer = buffer.lstrip()
                    if not buffer:
                        break

                    # O formato -T json do TShark é um array aberto durante
                    # toda a captura. Não se pode esperar pelo ']' final.
                    if buffer.startswith("["):
                        array_mode = True
                        buffer = buffer[1:]
                        continue

                    if buffer.startswith(","):
                        buffer = buffer[1:]
                        continue

                    if buffer.startswith("]"):
                        array_mode = False
                        buffer = buffer[1:]
                        continue

                    if buffer.startswith("{"):
                        try:
                            pacote, consumed = decoder.raw_decode(buffer)
                        except json.JSONDecodeError:
                            # O objeto ainda está incompleto; aguarda mais stdout.
                            break
                        buffer = buffer[consumed:]
                        try:
                            self._parse_tshark_json_dict(pacote)
                        except Exception as exc:
                            self._emit_log(f"[BRIDGE-JSON-ERR] Falha ao interpretar pacote: {exc}")
                        continue

                    # Descarta texto estranho antes do próximo delimitador JSON.
                    next_json = buffer.find("{")
                    if next_json >= 0:
                        buffer = buffer[next_json:]
                        continue
                    if array_mode:
                        # Mantém apenas o trecho potencialmente incompleto.
                        buffer = buffer[-1:]
                    else:
                        buffer = ""
                        break
        finally:
            try:
                self._proc.stdout.close()
            except Exception:
                pass

    def _udp_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.25)
        try:
            sock.bind((self.udp_host, self.udp_port))
            with self._sock_lock:
                self._udp_sock = sock
            self._udp_bind_error = None
            self._udp_ready_event.set()
        except OSError as exc:
            self._udp_bind_error = f"[BRIDGE-UDP-ERR] Falha no bind() em {self.udp_host}:{self.udp_port}: {exc}"
            self._emit_log(self._udp_bind_error)
            try:
                sock.close()
            except Exception:
                pass
            self._udp_ready_event.set()
            return
        try:
            while not self._stop_event.is_set():
                try:
                    data, _ = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    continue
                for chunk in data.decode("utf-8", errors="replace").splitlines():
                    if chunk.strip():
                        try:
                            payload = json.loads(chunk)
                            self._dispatch_event(payload)
                        except json.JSONDecodeError:
                            pass
        finally:
            self._close_udp_socket()

    def _resolve_tshark_interface(self, tshark_exe: str) -> str:
        """Resolve o nome/descrição do adaptador Windows para o dispositivo NPF do TShark."""
        selected = (self.interface or "").strip()
        if not selected or selected.casefold() in ("auto", "any"):
            app_iface = getattr(self.app, "interface_selecionada", None) if self.app is not None else None
            if app_iface is not None:
                try:
                    selected = str(app_iface.get()).strip()
                except Exception:
                    selected = ""

        result = subprocess.run(
            [tshark_exe, "-D"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "sem detalhes").strip()
            raise RuntimeError(f"TShark não conseguiu enumerar interfaces: {detail}")

        interfaces = []
        for line in (result.stdout or "").splitlines():
            match = re.match(r"^\s*(\d+)\.\s*(.+?)\s*$", line)
            if match:
                interfaces.append((match.group(1), match.group(2), line.strip()))
        if not interfaces:
            raise RuntimeError("TShark não encontrou interfaces Npcap. Verifique a instalação do Npcap.")

        aliases = [selected] if selected else []
        adapters = getattr(self.app, "network_adapters", []) if self.app is not None else []
        adapter = None
        if selected:
            for item in adapters or []:
                item_aliases = [str(item.get(k) or "").strip() for k in ("name", "description", "scapy_dev")]
                if any(a and a.casefold() == selected.casefold() for a in item_aliases):
                    adapter = item
                    break
            if adapter:
                # TShark normally displays the Windows connection alias ("Wi-Fi"),
                # while the SCADA selector may display InterfaceDescription (Qualcomm...).
                aliases.extend(str(adapter.get(k) or "").strip() for k in ("name", "description", "scapy_dev"))

            selected_low = {a.casefold() for a in aliases if a}
            for _index, device, full_line in interfaces:
                device_low = device.casefold()
                line_low = full_line.casefold()
                if any(a == device_low or a in line_low for a in selected_low):
                    return device.split(" (")[0].strip()
            raise RuntimeError(
                f"A interface selecionada '{selected}' não foi associada a uma interface do TShark. "
                f"Aliases verificados: {', '.join(a for a in aliases if a)}. "
                f"Interfaces disponíveis: {' | '.join(item[2] for item in interfaces)}"
            )

        # Sem seleção explícita, tenta associar pelo nome Windows do adaptador.
        for item in adapters or []:
            if item.get("ipv4"):
                aliases = [str(item.get(k) or "").strip() for k in ("name", "description", "scapy_dev")]
                for _index, device, full_line in interfaces:
                    line_low = full_line.casefold()
                    if any(a and (a.casefold() == device.casefold() or a.casefold() in line_low) for a in aliases):
                        return device.split(" (")[0].strip()
        return interfaces[0][1].split(" (")[0].strip()

    def _resolve_capture_mac(self) -> str:
        """Obtém o MAC físico da interface selecionada para excluir GOOSE local."""
        selected = (self.interface or "").strip()
        if (not selected or selected.casefold() in ("auto", "any")) and self.app is not None:
            app_iface = getattr(self.app, "interface_selecionada", None)
            if app_iface is not None:
                try:
                    selected = str(app_iface.get()).strip()
                except Exception:
                    selected = ""
        adapters = getattr(self.app, "network_adapters", []) if self.app is not None else []
        if not adapters and self.app is not None and hasattr(self.app, "discover_network_adapters"):
            try:
                adapters = self.app.discover_network_adapters() or []
                self.app.network_adapters = adapters
            except Exception:
                adapters = []

        adapter = None
        if selected and selected.casefold() not in ("auto", "any"):
            for item in adapters or []:
                aliases = (item.get("name", ""), item.get("description", ""), item.get("scapy_dev", ""))
                if any(str(alias).strip().casefold() == selected.casefold() for alias in aliases if alias):
                    adapter = item
                    break
        if adapter is None and selected:
            # Tenta usar a interface efetivamente selecionada no SCADA.
            for item in adapters or []:
                if any(str(item.get(k) or "").strip().casefold() == selected.casefold()
                       for k in ("name", "description", "scapy_dev")):
                    adapter = item
                    break
        if adapter is None:
            # Não adivinhar a interface quando a seleção é automática.
            raise RuntimeError("Não foi possível identificar o MAC da interface de captura; seleção explícita necessária.")

        mac = str(adapter.get("mac") or adapter.get("MacAddress") or "").strip().replace("-", ":").lower()
        if not re.fullmatch(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}", mac):
            raise RuntimeError(f"MAC inválido ou ausente para a interface '{selected}': {mac or 'vazio'}")
        return mac

    def start(self) -> bool:
        if self.is_running():
            return True
        self._stop_event.clear()
        self._udp_ready_event.clear()
        self._udp_bind_error = None
        self._udp_thread = threading.Thread(target=self._udp_loop, name="goose-udp-rx", daemon=True)
        self._udp_thread.start()
        if not self._udp_ready_event.wait(timeout=3.0):
            self._emit_log("[BRIDGE-UDP-ERR] Tempo esgotado aguardando bind() UDP.")
            self._stop_event.set()
            self._close_udp_socket()
            if self._udp_thread.is_alive():
                self._udp_thread.join(timeout=1.5)
            return False
        if self._udp_bind_error is not None:
            self._stop_event.set()
            self._close_udp_socket()
            if self._udp_thread.is_alive():
                self._udp_thread.join(timeout=1.5)
            return False
        tshark_exe = resolve_tshark_path()
        if not os.path.isfile(tshark_exe):
            self._emit_log(f"[BRIDGE-ERR] tshark não encontrado: {tshark_exe}")
            self._stop_event.set()
            self._close_udp_socket()
            if self._udp_thread.is_alive():
                self._udp_thread.join(timeout=1.5)
            return False
        try:
            capture_interface = self._resolve_tshark_interface(tshark_exe)
        except Exception as exc:
            self._emit_log(f"[BRIDGE-IFACE-ERR] {exc}")
            self._stop_event.set()
            self._close_udp_socket()
            if self._udp_thread and self._udp_thread.is_alive():
                self._udp_thread.join(timeout=1.5)
            return False
        # Não excluir o MAC da interface: em VMware Bridge sobre Wi-Fi,
        # quadros GOOSE originados na VM podem aparecer com o MAC do host.
        # A exclusão por MAC descartaria justamente os quadros do IEDScout.
        capture_filter = "(ether proto 0x88b8 or (vlan and ether proto 0x88b8))"
        if not self.capture_own:
            try:
                capture_mac = self._resolve_capture_mac()
                capture_filter = (
                    f"not ether src {capture_mac} and "
                    "(ether proto 0x88b8 or (vlan and ether proto 0x88b8))"
                )
                self._emit_log(f"[BRIDGE] MAC local excluído por opção: {capture_mac}")
            except Exception as exc:
                self._emit_log(f"[BRIDGE-MAC-WARN] Não foi possível excluir quadros próprios: {exc}. Captura sem exclusão.")
        args = [
            tshark_exe,
            "-n",
            "-p",
            "-i", capture_interface,
            "-f", capture_filter,
            "-T", "json",
            "-l",
        ]
        self._emit_log(f"[BRIDGE] Interface de captura: {capture_interface}")
        self._emit_log(f"[BRIDGE] Capturar quadros próprios: {'SIM' if self.capture_own else 'NÃO'}")
        self._emit_log(f"[BRIDGE] Iniciando tshark: {' '.join(args)}")
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self._proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation_flags,
            )
        except Exception as exc:
            self._emit_log(f"[BRIDGE-ERR] Falha ao iniciar tshark: {exc}")
            self._proc = None
            self._stop_event.set()
            self._close_udp_socket()
            if self._udp_thread.is_alive():
                self._udp_thread.join(timeout=1.5)
            return False
        self._stdout_thread = threading.Thread(target=self._tshark_stdout_loop, name="tshark-stdout-rx", daemon=True)
        self._stdout_thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        self._close_udp_socket()
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None
        if self._stdout_thread and self._stdout_thread.is_alive():
            self._stdout_thread.join(timeout=1.5)
        if self._udp_thread and self._udp_thread.is_alive():
            self._udp_thread.join(timeout=1.5)

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None


GooseSubscriberBridge = GooseSubscriberModule
