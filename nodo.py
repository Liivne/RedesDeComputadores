"""
Simula un estanque industrial (nivel y presión) y envía telemetría
al servidor central vía UDP.
"""

import socket
import json
import time
import random
import hashlib
import argparse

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

        # Cambio de dirección de flujo ocasional (más realista)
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


def main():
    parser = argparse.ArgumentParser(description="Nodo simulado de estanque industrial")
    parser.add_argument("--id", default="estanque_1", help="Identificador del nodo")
    parser.add_argument("--ip", default=SERVIDOR_IP, help="IP del servidor")
    parser.add_argument("--puerto", type=int, default=SERVIDOR_PUERTO, help="Puerto del servidor")
    parser.add_argument("--intervalo", type=float, default=INTERVALO_ENVIO, help="Segundos entre envíos")
    args = parser.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    estanque = Estanque(
        nivel_inicial=random.uniform(30, 70),
        presion_inicial=1.0,
    )

    seq = 0
    print(f"[{args.id}] Iniciando transmisión hacia {args.ip}:{args.puerto}")

    try:
        while True:
            anomalia = estanque.actualizar()
            mensaje = construir_mensaje(args.id, seq, estanque, anomalia)
            data = json.dumps(mensaje).encode("utf-8")
            sock.sendto(data, (args.ip, args.puerto))

            estado = f"nivel={mensaje['nivel']:6.2f} presion={mensaje['presion']:5.2f}"
            if anomalia:
                estado += f"  ANOMALÍA: {anomalia}"
            print(f"[{args.id}] seq={seq} {estado}")

            seq += 1
            time.sleep(args.intervalo)

    except KeyboardInterrupt:
        print(f"\n[{args.id}] Transmisión detenida por el usuario.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
