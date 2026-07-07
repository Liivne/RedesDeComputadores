# Sistema de Telemetría y Monitoreo Remoto de Estanques Industriales

**Grupo 11 — Redes de Computadores**
Sistema de monitoreo remoto seguro para un entorno ciberfísico simulado (proceso industrial de estanques).

## Descripción

El sistema simula uno o más estanques industriales (`nodo.py`) que envían telemetría de nivel y presión por **UDP** a un servidor central (`servidor.py`). El servidor procesa los mensajes de forma concurrente (un hilo por datagrama), valida su integridad (checksum SHA-256) y su rango físico, detecta desconexiones mediante un *watchdog* de timeout, registra todo en un archivo CSV, y muestra el estado de cada nodo en tiempo real en un dashboard gráfico (tkinter).

## Requisitos

- **Python 3.8 o superior** (recomendado 3.10+).
- **tkinter**, incluido en la interfaz gráfica de ambos programas.
  - Windows / macOS: viene incluido con la instalación estándar de Python.
  - Linux (Ubuntu/Debian): si no está instalado, ejecutar:
    ```bash
    sudo apt install python3-tk
    ```

## Archivos del proyecto

| Archivo | Descripción |
|---|---|
| `servidor.py` | Servidor central UDP multihebra + dashboard gráfico. |
| `nodo.py` | Simulador de un estanque industrial + panel de control gráfico. |
| `registro_telemetria.csv` | Se genera automáticamente al ejecutar el servidor (no incluido inicialmente). |

## Instrucciones de ejecución

### 1. Iniciar el servidor

```bash
python3 servidor.py
```

Al ejecutarlo se abre una ventana con:
- Una **tabla de nodos** que muestra en tiempo real: ID, nivel, presión, estado (OK/ALARMA), anomalía actual, última anomalía registrada, validez del checksum, hora del último reporte e IP de origen.
- Un **log de eventos** con mensajes de conexión, alertas, checksums inválidos y datos fuera de rango.

El servidor queda escuchando en `0.0.0.0:9000` (UDP) y comienza a escribir en `registro_telemetria.csv` en la misma carpeta donde se ejecuta. Si un nodo deja de reportar por más de 5 segundos, se marca en estado **ALARMA** ("pérdida de enlace").

> Debe iniciarse **antes** que los nodos, para no perder los primeros mensajes.

### 2. Iniciar uno o más nodos

```bash
python3 nodo.py
```

Cada ejecución abre una ventana individual con:
- Campos configurables: **ID del nodo**, **IP del servidor** (`127.0.0.1` por defecto), **puerto** (`9000` por defecto) e **intervalo de envío** en segundos.
- Una visualización del nivel del estanque (barra de "agua").
- Botón **Iniciar envío / Detener envío**.
- Botones de prueba (ver sección siguiente).

Para simular varios estanques en paralelo:
1. Abrir una terminal nueva por cada nodo (o ejecutar `python3 nodo.py` varias veces).
2. En cada ventana, cambiar el campo **ID nodo** para que sea único (ej. `estanque_1`, `estanque_2`, `estanque_3`).
3. Presionar **Iniciar envío** en cada una.

### Botones de prueba (en `nodo.py`)

Permiten validar la robustez del servidor sin modificar código:

| Botón | Efecto |
|---|---|
| Forzar fuga | El próximo mensaje simula una caída brusca de nivel. |
| Forzar sobrepresión | El próximo mensaje simula un alza brusca de presión. |
| Forzar fuera de rango | Envía un nivel inválido (137.5%) para probar la validación de rango físico del servidor. |
| Corromper checksum | Envía el mensaje con un checksum inválido, para verificar que el servidor lo detecte. |

## Salida: `registro_telemetria.csv`

Columnas generadas por el servidor:

```
timestamp_recepcion, id_nodo, seq, nivel, presion, anomalia, checksum_valido, origen_ip
```

## Solución de problemas

- **`OSError: [Errno 98] Address already in use`**: ya hay una instancia de `servidor.py` corriendo (o quedó un proceso colgado). Cerrar la ventana anterior o finalizar el proceso antes de volver a ejecutar.
- **`ModuleNotFoundError: No module named 'tkinter'`** (Linux): instalar `python3-tk` (ver Requisitos).
- **El servidor no recibe datos**: verificar que la IP y el puerto configurados en `nodo.py` coincidan con los del servidor, y que no haya un firewall local bloqueando el puerto UDP 9000.

## Validación con Wireshark / Nmap

- **Wireshark**: capturar en la interfaz de *loopback* mientras ambos programas están corriendo. Debe observarse tráfico UDP puro hacia el puerto 9000, sin flags SYN/ACK previos (no hay establecimiento de conexión, a diferencia de TCP).
- **Nmap**: con el servidor activo, escanear el puerto UDP:
  ```bash
  nmap -sU -p 9000 127.0.0.1
  ```
  Debe reportar el puerto como `open` o `open|filtered`.
