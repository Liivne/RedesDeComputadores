"""
servidor.py - Servidor central multihebra con interfaz gráfica (tkinter)
para el sistema de telemetría de estanques industriales.

Recibe telemetría UDP de uno o más nodos, valida los mensajes (checksum,
rango físico), detecta desconexiones mediante un watchdog de timeout,
registra todo en CSV y muestra el estado en tiempo real en un dashboard.

"""

import socket
import json
import hashlib
import threading
import time
import csv
import os
import queue
from datetime import datetime

import tkinter as tk
from tkinter import ttk

# ------------------ Configuración ------------------
HOST = "0.0.0.0"
PUERTO = 9000
TIMEOUT_NODO = 5.0
ARCHIVO_CSV = "registro_telemetria.csv"
BUFFER_SIZE = 4096
lock_csv = threading.Lock()
lock_estado = threading.Lock()
ultimos_reportes = {}
nodos_alarma = set()
nodos_info = {}
ultimas_anomalias = {}
cola_eventos = queue.Queue()


def inicializar_csv():
    if not os.path.exists(ARCHIVO_CSV):
        with open(ARCHIVO_CSV, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "timestamp_recepcion", "id_nodo", "seq", "nivel",
                "presion", "anomalia", "checksum_valido", "origen_ip"
            ])


def validar_checksum(payload: dict) -> bool:
    """Recalcula el checksum del mensaje y lo compara con el recibido."""
    recibido = payload.get("checksum")
    if recibido is None:
        return False
    copia = {k: v for k, v in payload.items() if k != "checksum"}
    calculado = hashlib.sha256(
        json.dumps(copia, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return calculado == recibido


def registrar_csv(fila: list):
    with lock_csv:
        with open(ARCHIVO_CSV, "a", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(fila)


def procesar_mensaje(data: bytes, addr):
    """Se ejecuta en un hilo por cada datagrama recibido."""
    ahora_dt = datetime.now()
    ahora = ahora_dt.isoformat(timespec="seconds")

    try:
        payload = json.loads(data.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        registrar_csv([ahora, "desconocido", -1, "", "", "json_invalido", False, addr[0]])
        cola_eventos.put({"tipo": "log", "nivel": "error",
                           "texto": f"[!] Datagrama inválido (no es JSON) desde {addr}"})
        return

    campos_esperados = {"id_nodo", "seq", "timestamp", "nivel", "presion", "checksum"}
    if not campos_esperados.issubset(payload.keys()):
        registrar_csv([ahora, payload.get("id_nodo", "desconocido"), -1, "", "", "campos_faltantes", False, addr[0]])
        cola_eventos.put({"tipo": "log", "nivel": "error",
                           "texto": f"[!] Mensaje incompleto desde {addr}"})
        return

    checksum_ok = validar_checksum(payload)
    if not checksum_ok:
        cola_eventos.put({"tipo": "log", "nivel": "warn",
                           "texto": f"[!] Checksum inválido de {payload['id_nodo']} (posible corrupción)"})

    dato_valido = 0 <= payload["nivel"] <= 100 and payload["presion"] >= 0
    if not dato_valido:
        cola_eventos.put({"tipo": "log", "nivel": "warn",
                           "texto": f"[!] Dato fuera de rango físico desde {payload['id_nodo']}: "
                                    f"nivel={payload['nivel']} presion={payload['presion']}"})

    with lock_estado:
        ultimos_reportes[payload["id_nodo"]] = time.time()
        reconectado = payload["id_nodo"] in nodos_alarma
        if reconectado:
            nodos_alarma.discard(payload["id_nodo"])

    if reconectado:
        cola_eventos.put({"tipo": "log", "nivel": "ok",
                           "texto": f"[OK] Enlace restablecido con {payload['id_nodo']}"})

    anomalia = payload.get("anomalia") or ("dato_fuera_de_rango" if not dato_valido else "")
    if anomalia:
        cola_eventos.put({"tipo": "log", "nivel": "alerta",
                           "texto": f"[ALERTA] {payload['id_nodo']} reporta anomalía: {anomalia}"})

    registrar_csv([
        ahora, payload["id_nodo"], payload["seq"],
        payload["nivel"], payload["presion"],
        anomalia, checksum_ok, addr[0]
    ])

    with lock_estado:
        entrada = nodos_info.get(payload["id_nodo"], {
            "ultima_anomalia": "", "ultima_anomalia_hora": "", "ultima_anomalia_ts": 0.0
        })
        entrada.update({
            "nivel": payload["nivel"],
            "presion": payload["presion"],
            "seq": payload["seq"],
            "anomalia": anomalia,
            "checksum_valido": checksum_ok,
            "ip": addr[0],
            "ultimo_reporte": ahora_dt.strftime("%H:%M:%S"),
            "estado": "ALARMA" if payload["id_nodo"] in nodos_alarma else "OK",
        })
        if anomalia:
            entrada["ultima_anomalia"] = anomalia
            entrada["ultima_anomalia_hora"] = ahora_dt.strftime("%H:%M:%S")
            entrada["ultima_anomalia_ts"] = time.time()
        nodos_info[payload["id_nodo"]] = entrada

    cola_eventos.put({"tipo": "actualizar_tabla"})


def watchdog_timeout():
    """Hilo en segundo plano que revisa periódicamente si algún nodo dejó de reportar."""
    while True:
        time.sleep(1.0)
        ahora = time.time()
        with lock_estado:
            for nodo_id, ultimo in list(ultimos_reportes.items()):
                if ahora - ultimo > TIMEOUT_NODO and nodo_id not in nodos_alarma:
                    nodos_alarma.add(nodo_id)
                    if nodo_id in nodos_info:
                        nodos_info[nodo_id]["estado"] = "ALARMA"
                    cola_eventos.put({"tipo": "log", "nivel": "alarma",
                                       "texto": f"[ALARMA] Pérdida de enlace con {nodo_id} "
                                                f"(sin datos hace {ahora - ultimo:.1f}s)"})
                    cola_eventos.put({"tipo": "actualizar_tabla"})


def hilo_servidor_udp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((HOST, PUERTO))
    cola_eventos.put({"tipo": "log", "nivel": "ok",
                       "texto": f"[servidor] Escuchando en {HOST}:{PUERTO} (UDP) — CSV: {ARCHIVO_CSV}"})
    while True:
        try:
            data, addr = sock.recvfrom(BUFFER_SIZE)
        except OSError:
            break
        hilo = threading.Thread(target=procesar_mensaje, args=(data, addr), daemon=True)
        hilo.start()


# ------------------ Interfaz gráfica ------------------
class DashboardServidor(tk.Tk):
    COLOR_FONDO = "#101418"
    COLOR_PANEL = "#182028"
    COLOR_TEXTO = "#e6edf3"

    def __init__(self):
        super().__init__()
        self.title("Servidor de Telemetría — Estanques Industriales")
        self.geometry("980x600")
        self.configure(bg=self.COLOR_FONDO)
        self._construir_widgets()
        self.after(200, self._poll_cola)
        self.after(500, self._tick_resalte)

    def _construir_widgets(self):
        estilo = ttk.Style(self)
        estilo.theme_use("clam")
        estilo.configure("Treeview",
                          background=self.COLOR_PANEL, fieldbackground=self.COLOR_PANEL,
                          foreground=self.COLOR_TEXTO, rowheight=26, font=("Consolas", 10))
        estilo.configure("Treeview.Heading", font=("Consolas", 10, "bold"))
        estilo.map("Treeview", background=[("selected", "#2d6cdf")])

        tk.Label(self, text="Sistema de Telemetría — Nivel y Presión de Estanques",
                 bg=self.COLOR_FONDO, fg=self.COLOR_TEXTO,
                 font=("Segoe UI", 14, "bold")).pack(pady=(10, 4))

        tk.Label(self, text=f"Escuchando en {HOST}:{PUERTO} (UDP)  |  Timeout de nodo: {TIMEOUT_NODO}s  |  CSV: {ARCHIVO_CSV}",
                 bg=self.COLOR_FONDO, fg="#9aa5b1", font=("Consolas", 9)).pack(pady=(0, 8))

        cont = tk.Frame(self, bg=self.COLOR_FONDO)
        cont.pack(fill="both", expand=True, padx=10, pady=5)

        columnas = ("id", "nivel", "presion", "estado", "anomalia", "ultima_anomalia",
                    "checksum", "ultimo", "ip")
        self.tabla = ttk.Treeview(cont, columns=columnas, show="headings", height=10)
        encabezados = {"id": "Nodo", "nivel": "Nivel (%)", "presion": "Presión",
                        "estado": "Estado", "anomalia": "Anomalía",
                        "ultima_anomalia": "Última anomalía", "checksum": "Checksum",
                        "ultimo": "Últ. reporte", "ip": "IP origen"}
        anchos = {"id": 90, "nivel": 80, "presion": 80, "estado": 90,
                  "anomalia": 120, "ultima_anomalia": 170, "checksum": 80,
                  "ultimo": 90, "ip": 110}
        for c in columnas:
            self.tabla.heading(c, text=encabezados[c])
            self.tabla.column(c, width=anchos[c], anchor="center")
        self.tabla.tag_configure("ok", background="#123a24")
        self.tabla.tag_configure("alarma", background="#3a1414")
        # Resalte temporal: fila en naranja mientras la anomalía es "reciente"
        self.tabla.tag_configure("anomalia_reciente", background="#5a3d13")
        self.tabla.pack(fill="x", pady=(0, 8))

        log_frame = tk.Frame(cont, bg=self.COLOR_FONDO)
        log_frame.pack(fill="both", expand=True)
        tk.Label(log_frame, text="Registro de eventos", bg=self.COLOR_FONDO,
                 fg=self.COLOR_TEXTO, font=("Segoe UI", 10, "bold")).pack(anchor="w")

        self.log = tk.Text(log_frame, bg="#0b0e11", fg=self.COLOR_TEXTO, insertbackground="white",
                            font=("Consolas", 9), height=16, state="disabled", wrap="word")
        scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.log.tag_configure("ok", foreground="#2ecc71")
        self.log.tag_configure("warn", foreground="#f1c40f")
        self.log.tag_configure("error", foreground="#e74c3c")
        self.log.tag_configure("alerta", foreground="#e67e22")
        self.log.tag_configure("alarma", foreground="#e74c3c")
        self.log.tag_configure("info", foreground="#9aa5b1")

    def _escribir_log(self, texto, nivel="info"):
        self.log.configure(state="normal")
        marca = datetime.now().strftime("%H:%M:%S")
        self.log.insert("end", f"[{marca}] {texto}\n", nivel)
        self.log.see("end")
        self.log.configure(state="disabled")


    DURACION_RESALTE = 3.0

    def _refrescar_tabla(self):
        with lock_estado:
            info_copia = {k: dict(v) for k, v in nodos_info.items()}
        ahora = time.time()
        self.tabla.delete(*self.tabla.get_children())
        for nodo_id, info in sorted(info_copia.items()):
            reciente = (ahora - info.get("ultima_anomalia_ts", 0.0)) < self.DURACION_RESALTE
            if reciente:
                tag = "anomalia_reciente"
            elif info["estado"] == "ALARMA":
                tag = "alarma"
            else:
                tag = "ok"

            ultima_anomalia_txt = "—"
            if info.get("ultima_anomalia"):
                ultima_anomalia_txt = f"{info['ultima_anomalia']} ({info['ultima_anomalia_hora']})"

            self.tabla.insert("", "end", iid=nodo_id, values=(
                nodo_id, info["nivel"], info["presion"], info["estado"],
                info["anomalia"] or "—",
                ultima_anomalia_txt,
                "OK" if info["checksum_valido"] else "MAL",
                info["ultimo_reporte"], info["ip"]
            ), tags=(tag,))

    def _poll_cola(self):
        try:
            while True:
                evento = cola_eventos.get_nowait()
                if evento["tipo"] == "log":
                    self._escribir_log(evento["texto"], evento.get("nivel", "info"))
                elif evento["tipo"] == "actualizar_tabla":
                    self._refrescar_tabla()
        except queue.Empty:
            pass
        self.after(200, self._poll_cola)

    def _tick_resalte(self):
        """Refresca la tabla periódicamente aunque no lleguen mensajes nuevos,
        para que el resalte naranja se apague solo tras DURACION_RESALTE segundos."""
        self._refrescar_tabla()
        self.after(500, self._tick_resalte)


def main():
    inicializar_csv()
    threading.Thread(target=hilo_servidor_udp, daemon=True).start()
    threading.Thread(target=watchdog_timeout, daemon=True).start()

    app = DashboardServidor()
    app.mainloop()


if __name__ == "__main__":
    main()