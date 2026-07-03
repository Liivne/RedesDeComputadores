"""
Simula un estanque industrial (nivel y presión) y envía telemetría
al servidor central vía UDP. Incluye panel de control gráfico (tkinter).

El modelo físico del estanque (clase Estanque), el cálculo de checksum y
la construcción del mensaje son los mismos que en la versión de consola;
solo se reemplaza el bucle while + sleep por un ciclo controlado desde la
interfaz mediante root.after(), y se agregan controles visuales y botones
de prueba (forzar anomalía, corromper checksum) para validar el servidor.
"""

import socket
import json
import time
import random
import hashlib

import tkinter as tk

# ------------------ Configuración ------------------
SERVIDOR_IP = "127.0.0.1"    # IP del servidor central (localhost por defecto)
SERVIDOR_PUERTO = 9000
INTERVALO_ENVIO = 1.0        # segundos entre envíos
PROB_ANOMALIA = 0.05         # probabilidad de generar un evento anómalo


class Estanque:
    """Modelo matemático simple de llenado/vaciado de un estanque."""

    def __init__(self, nivel_inicial=50.0, presion_inicial=1.0):
        self.nivel = nivel_inicial       # 0 a 100
        self.presion = presion_inicial   # bar, valor de referencia ~1.0
        self.flujo = random.choice([-1, 1]) * random.uniform(0.5, 1.5)

    def actualizar(self):
        """Avanza un paso de simulación. Puede generar anomalías."""
        anomalia = None

        # Cambio de dirección de flujo ocasional
        if random.random() < 0.1:
            self.flujo = random.choice([-1, 1]) * random.uniform(0.5, 1.5)

        self.nivel += self.flujo
        self.nivel = max(0.0, min(100.0, self.nivel))

        # La presión sube proporcional al nivel + ruido
        self.presion = 1.0 + (self.nivel / 100.0) * 2.0 + random.uniform(-0.05, 0.05)

        # Simular anomalías: fuga o sobrepresión
        if random.random() < PROB_ANOMALIA:
            tipo = random.choice(["fuga", "sobrepresion"])
            if tipo == "fuga":
                self.nivel -= random.uniform(5, 15)
                self.nivel = max(0.0, self.nivel)
                anomalia = "fuga"
            else:
                self.presion += random.uniform(1.0, 3.0)
                anomalia = "sobrepresion"

        return anomalia


def calcular_checksum(payload: dict) -> str:
    """Calcula un hash SHA-256 sobre el contenido del mensaje (sin el propio checksum)."""
    datos = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(datos).hexdigest()


def construir_mensaje(nodo_id: str, seq: int, estanque: Estanque, anomalia):
    payload = {
        "id_nodo": nodo_id,
        "seq": seq,
        "timestamp": time.time(),
        "nivel": round(estanque.nivel, 2),
        "presion": round(estanque.presion, 3),
        "anomalia": anomalia,
    }
    payload["checksum"] = calcular_checksum(payload)
    return payload


# ------------------ Interfaz gráfica ------------------
class NodoEstanqueGUI(tk.Tk):
    COLOR_FONDO = "#101418"
    COLOR_PANEL = "#182028"
    COLOR_TEXTO = "#e6edf3"
    COLOR_AGUA = "#2d6cdf"
    COLOR_ALARMA = "#c0392b"

    def __init__(self):
        super().__init__()
        self.title("Nodo — Simulador de Estanque")
        self.geometry("640x660")
        self.configure(bg=self.COLOR_FONDO)

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.estanque = Estanque(nivel_inicial=random.uniform(30, 70), presion_inicial=1.0)
        self.seq = 0
        self.enviando = False
        self.forzar_anomalia = None
        self.forzar_fuera_rango_una_vez = False
        self.corromper_checksum_una_vez = False

        self._construir_widgets()

    # ---------- Interfaz ----------
    def _construir_widgets(self):
        tk.Label(self, text="Nodo simulado — Estanque industrial",
                 bg=self.COLOR_FONDO, fg=self.COLOR_TEXTO,
                 font=("Segoe UI", 14, "bold")).pack(pady=(10, 4))

        conexion = tk.Frame(self, bg=self.COLOR_PANEL, padx=10, pady=8)
        conexion.pack(fill="x", padx=10, pady=6)

        tk.Label(conexion, text="ID nodo:", bg=self.COLOR_PANEL, fg=self.COLOR_TEXTO).grid(row=0, column=0, sticky="w")
        self.entry_id = tk.Entry(conexion, width=14)
        self.entry_id.insert(0, "estanque_1")
        self.entry_id.grid(row=0, column=1, padx=5)

        tk.Label(conexion, text="Servidor IP:", bg=self.COLOR_PANEL, fg=self.COLOR_TEXTO).grid(row=0, column=2, sticky="w")
        self.entry_ip = tk.Entry(conexion, width=14)
        self.entry_ip.insert(0, SERVIDOR_IP)
        self.entry_ip.grid(row=0, column=3, padx=5)

        tk.Label(conexion, text="Puerto:", bg=self.COLOR_PANEL, fg=self.COLOR_TEXTO).grid(row=0, column=4, sticky="w")
        self.entry_puerto = tk.Entry(conexion, width=8)
        self.entry_puerto.insert(0, str(SERVIDOR_PUERTO))
        self.entry_puerto.grid(row=0, column=5, padx=5)

        tk.Label(conexion, text="Intervalo (s):", bg=self.COLOR_PANEL, fg=self.COLOR_TEXTO).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.entry_intervalo = tk.Entry(conexion, width=8)
        self.entry_intervalo.insert(0, str(INTERVALO_ENVIO))
        self.entry_intervalo.grid(row=1, column=1, padx=5, pady=(6, 0), sticky="w")

        # --- Visualización del estanque ---
        vis = tk.Frame(self, bg=self.COLOR_FONDO)
        vis.pack(pady=10)

        self.canvas = tk.Canvas(vis, width=160, height=260, bg="#0b0e11", highlightthickness=1,
                                 highlightbackground="#333")
        self.canvas.pack(side="left", padx=20)
        self.canvas.create_rectangle(5, 5, 155, 255, outline="#555", width=2)
        self.rect_agua = self.canvas.create_rectangle(7, 253, 153, 253, fill=self.COLOR_AGUA, width=0)

        panel_datos = tk.Frame(vis, bg=self.COLOR_FONDO)
        panel_datos.pack(side="left", padx=10)

        self.lbl_nivel = tk.Label(panel_datos, text="Nivel: -- %", bg=self.COLOR_FONDO,
                                   fg=self.COLOR_TEXTO, font=("Consolas", 13))
        self.lbl_nivel.pack(anchor="w", pady=4)
        self.lbl_presion = tk.Label(panel_datos, text="Presión: --", bg=self.COLOR_FONDO,
                                     fg=self.COLOR_TEXTO, font=("Consolas", 13))
        self.lbl_presion.pack(anchor="w", pady=4)
        self.lbl_flujo = tk.Label(panel_datos, text="Flujo: --", bg=self.COLOR_FONDO,
                                   fg="#9aa5b1", font=("Consolas", 10))
        self.lbl_flujo.pack(anchor="w", pady=4)
        self.lbl_seq = tk.Label(panel_datos, text="Seq: 0", bg=self.COLOR_FONDO,
                                 fg="#9aa5b1", font=("Consolas", 10))
        self.lbl_seq.pack(anchor="w", pady=4)
        self.lbl_estado = tk.Label(panel_datos, text="Detenido", bg=self.COLOR_FONDO,
                                    fg="#9aa5b1", font=("Consolas", 11, "bold"))
        self.lbl_estado.pack(anchor="w", pady=4)

        # --- Botones de control ---
        botones = tk.Frame(self, bg=self.COLOR_FONDO)
        botones.pack(pady=10)

        self.btn_iniciar = tk.Button(botones, text="Iniciar envío", bg="#1f8b4c", fg="white",
                                      font=("Segoe UI", 10, "bold"), width=16, command=self._alternar_envio)
        self.btn_iniciar.grid(row=0, column=0, padx=6, pady=4)

        tk.Button(botones, text="Forzar fuga", bg="#e67e22", fg="white",
                  width=14, command=lambda: self._forzar_anomalia("fuga")).grid(row=0, column=1, padx=6, pady=4)

        tk.Button(botones, text="Forzar sobrepresión", bg="#c0392b", fg="white",
                  width=18, command=lambda: self._forzar_anomalia("sobrepresion")).grid(row=0, column=2, padx=6, pady=4)

        tk.Button(botones, text="Forzar fuera de rango", bg="#c0392b", fg="white",
                  width=20, command=self._forzar_fuera_rango).grid(row=1, column=0, padx=6, pady=4)

        tk.Button(botones, text="Corromper checksum", bg="#8e44ad", fg="white",
                  width=20, command=self._corromper_checksum).grid(row=1, column=1, padx=6, pady=4)

        # --- Log de mensajes enviados ---
        tk.Label(self, text="Mensajes enviados", bg=self.COLOR_FONDO, fg=self.COLOR_TEXTO,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=(10, 0))
        self.log = tk.Text(self, height=9, bg="#0b0e11", fg=self.COLOR_TEXTO,
                            font=("Consolas", 8), state="disabled")
        self.log.pack(fill="both", expand=True, padx=14, pady=(2, 10))

    # ---------- Controles ----------
    def _alternar_envio(self):
        self.enviando = not self.enviando
        if self.enviando:
            self.btn_iniciar.configure(text="Detener envío", bg="#c0392b")
            self.lbl_estado.configure(text="Enviando", fg="#2ecc71")
            self._log(f"[{self.entry_id.get()}] Iniciando transmisión hacia "
                       f"{self.entry_ip.get()}:{self.entry_puerto.get()}")
            self._ciclo()
        else:
            self.btn_iniciar.configure(text="Iniciar envío", bg="#1f8b4c")
            self.lbl_estado.configure(text="Detenido", fg="#9aa5b1")

    def _forzar_anomalia(self, tipo):
        self.forzar_anomalia = tipo
        self._log(f"-> Próximo mensaje forzado con anomalía: {tipo}")

    def _forzar_fuera_rango(self):
        self.forzar_fuera_rango_una_vez = True
        self._log("-> Próximo mensaje forzado fuera de rango físico (nivel inválido).")

    def _corromper_checksum(self):
        self.corromper_checksum_una_vez = True
        self._log("-> Próximo mensaje se enviará con checksum corrupto.")

    # ---------- Simulación y envío ----------
    def _redibujar_tanque(self):
        altura_total = 248
        alto_agua = (self.estanque.nivel / 100.0) * altura_total
        y_top = 253 - alto_agua
        self.canvas.coords(self.rect_agua, 7, y_top, 153, 253)
        color = self.COLOR_ALARMA if self.estanque.nivel >= 95 or self.estanque.nivel <= 2 else self.COLOR_AGUA
        self.canvas.itemconfig(self.rect_agua, fill=color)

    def _log(self, texto):
        self.log.configure(state="normal")
        marca = time.strftime("%H:%M:%S")
        self.log.insert("end", f"[{marca}] {texto}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _ciclo(self):
        if not self.enviando:
            return

        anomalia = self.estanque.actualizar()

        # Anomalía forzada manualmente desde la interfaz
        if self.forzar_anomalia:
            tipo = self.forzar_anomalia
            self.forzar_anomalia = None
            if tipo == "fuga":
                self.estanque.nivel = max(0.0, self.estanque.nivel - random.uniform(5, 15))
            else:
                self.estanque.presion += random.uniform(1.0, 3.0)
            anomalia = tipo

        nodo_id = self.entry_id.get().strip() or "estanque_1"
        self.seq += 1
        mensaje = construir_mensaje(nodo_id, self.seq, self.estanque, anomalia)

        if self.forzar_fuera_rango_una_vez:
            mensaje["nivel"] = 137.5
            mensaje["checksum"] = calcular_checksum(
                {k: v for k, v in mensaje.items() if k != "checksum"}
            )
            self.forzar_fuera_rango_una_vez = False

        if self.corromper_checksum_una_vez:
            mensaje["checksum"] = "0" * 64
            self.corromper_checksum_una_vez = False

        try:
            ip = self.entry_ip.get().strip() or SERVIDOR_IP
            puerto = int(self.entry_puerto.get().strip() or SERVIDOR_PUERTO)
            data = json.dumps(mensaje).encode("utf-8")
            self.sock.sendto(data, (ip, puerto))

            estado = f"seq={self.seq} nivel={mensaje['nivel']:6.2f} presion={mensaje['presion']:5.2f}"
            if anomalia:
                estado += f"  ANOMALÍA: {anomalia}"
            self._log(f"[{nodo_id}] {estado}")
        except Exception as e:
            self._log(f"ERROR enviando datagrama: {e}")

        self.lbl_nivel.configure(text=f"Nivel: {self.estanque.nivel:.1f} %")
        self.lbl_presion.configure(text=f"Presión: {self.estanque.presion:.2f} bar")
        self.lbl_flujo.configure(text=f"Flujo: {self.estanque.flujo:+.2f}")
        self.lbl_seq.configure(text=f"Seq: {self.seq}")
        self._redibujar_tanque()

        try:
            intervalo = float(self.entry_intervalo.get().strip() or INTERVALO_ENVIO)
        except ValueError:
            intervalo = INTERVALO_ENVIO
        self.after(max(50, int(intervalo * 1000)), self._ciclo)


def main():
    app = NodoEstanqueGUI()
    app.mainloop()


if __name__ == "__main__":
    main()