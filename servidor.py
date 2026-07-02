"""
Servidor central multihebra que recibe telemetría de nodos (estanques)
vía UDP, valida los mensajes, detecta desconexiones y registra todo
en un archivo CSV.

"""

import socket
import json
import hashlib
import threading
import time
import csv
import os
from datetime import datetime

# ------------------ Configuración ------------------
HOST = "0.0.0.0"
PUERTO = 9000
TIMEOUT_NODO = 5.0            # segundos sin datos antes de alarma de desconexión
ARCHIVO_CSV = "registro_telemetria.csv"
BUFFER_SIZE = 4096

# ------------------ Estado compartido ------------------
lock_csv = threading.Lock()
lock_estado = threading.Lock()
ultimos_reportes = {}   # id_nodo -> timestamp del último mensaje recibido
nodos_alarma = set()    # nodos actualmente en estado de "pérdida de enlace"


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
    ahora = datetime.now().isoformat()

    try:
        payload = json.loads(data.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        print(f"[!] Datagrama inválido (no es JSON) desde {addr}")
        registrar_csv([ahora, "desconocido", -1, "", "", "json_invalido", False, addr[0]])
        return

    campos_esperados = {"id_nodo", "seq", "timestamp", "nivel", "presion", "checksum"}
    if not campos_esperados.issubset(payload.keys()):
        print(f"[!] Mensaje incompleto desde {addr}")
        registrar_csv([ahora, payload.get("id_nodo", "desconocido"), -1, "", "", "campos_faltantes", False, addr[0]])
        return

    checksum_ok = validar_checksum(payload)
    if not checksum_ok:
        print(f"[!] Checksum inválido de {payload['id_nodo']} (posible corrupción)")

    # Validación de rango de datos físicos
    dato_valido = 0 <= payload["nivel"] <= 100 and payload["presion"] >= 0
    if not dato_valido:
        print(f"[!] Dato fuera de rango físico desde {payload['id_nodo']}: "
              f"nivel={payload['nivel']} presion={payload['presion']}")

    # Actualizar estado de "última vez visto" para el watchdog de timeout
    with lock_estado:
        ultimos_reportes[payload["id_nodo"]] = time.time()
        if payload["id_nodo"] in nodos_alarma:
            nodos_alarma.discard(payload["id_nodo"])
            print(f"[OK] Enlace restablecido con {payload['id_nodo']}")

    anomalia = payload.get("anomalia") or ("dato_fuera_de_rango" if not dato_valido else "")
    if anomalia:
        print(f"[ALERTA] {payload['id_nodo']} reporta anomalía: {anomalia}")

    registrar_csv([
        ahora, payload["id_nodo"], payload["seq"],
        payload["nivel"], payload["presion"],
        anomalia, checksum_ok, addr[0]
    ])


def watchdog_timeout():
    """Hilo en segundo plano que revisa periódicamente si algún nodo dejó de reportar."""
    while True:
        time.sleep(1.0)
        ahora = time.time()
        with lock_estado:
            for nodo_id, ultimo in list(ultimos_reportes.items()):
                if ahora - ultimo > TIMEOUT_NODO and nodo_id not in nodos_alarma:
                    nodos_alarma.add(nodo_id)
                    print(f"[ALARMA] Pérdida de enlace con {nodo_id} "
                          f"(sin datos hace {ahora - ultimo:.1f}s)")


def main():
    inicializar_csv()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((HOST, PUERTO))
    print(f"[servidor] Escuchando en {HOST}:{PUERTO} (UDP)")
    print(f"[servidor] Registrando en {ARCHIVO_CSV}")

    hilo_watchdog = threading.Thread(target=watchdog_timeout, daemon=True)
    hilo_watchdog.start()

    try:
        while True:
            data, addr = sock.recvfrom(BUFFER_SIZE)
            hilo = threading.Thread(target=procesar_mensaje, args=(data, addr), daemon=True)
            hilo.start()
    except KeyboardInterrupt:
        print("\n[servidor] Detenido por el usuario.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()