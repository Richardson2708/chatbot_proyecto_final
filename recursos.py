"""Muestras de CPU y RAM de Windows en el equipo que ejecuta Flask."""
import ctypes
import os
from collections import deque
from ctypes import wintypes
from threading import Event, Lock, Thread
from time import time


class MemoriaWindows(ctypes.Structure):
    _fields_ = [
        ("longitud", wintypes.DWORD), ("porcentaje", wintypes.DWORD),
        ("total_fisica", ctypes.c_ulonglong), ("libre_fisica", ctypes.c_ulonglong),
        ("total_paginacion", ctypes.c_ulonglong), ("libre_paginacion", ctypes.c_ulonglong),
        ("total_virtual", ctypes.c_ulonglong), ("libre_virtual", ctypes.c_ulonglong),
        ("libre_virtual_ext", ctypes.c_ulonglong),
    ]


def tiempos_cpu():
    """Lee de Windows los contadores acumulados de actividad del procesador."""
    inactivo, kernel, usuario = (wintypes.FILETIME() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(
        ctypes.byref(inactivo), ctypes.byref(kernel), ctypes.byref(usuario)
    ):
        raise OSError("No se pudo leer el tiempo de CPU.")
    def ticks(valor):
        """Convierte la estructura FILETIME en un contador entero."""
        return (valor.dwHighDateTime << 32) | valor.dwLowDateTime

    return ticks(inactivo), ticks(kernel) + ticks(usuario)


def ram():
    """Lee el porcentaje y la cantidad de memoria física utilizada."""
    datos = MemoriaWindows()
    datos.longitud = ctypes.sizeof(datos)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(datos)):
        raise OSError("No se pudo leer la memoria física.")
    return {"ram_pct": datos.porcentaje,
            "ram_usada_gib": round((datos.total_fisica - datos.libre_fisica) / 2**30, 2),
            "ram_total_gib": round(datos.total_fisica / 2**30, 2)}


class Recursos:
    def __init__(self, intervalo=5, capacidad=360):
        """Prepara el historial acotado y los controles del muestreador."""
        self.intervalo = intervalo
        self.muestras = deque(maxlen=capacidad)
        self.lock = Lock()
        self.detener = Event()
        self.error = "" if os.name == "nt" else "La medición de recursos está disponible en Windows."
        self.hilo = None

    def iniciar(self):
        """Arranca el recolector de recursos en segundo plano."""
        if os.name == "nt" and self.hilo is None:
            self.hilo = Thread(target=self._muestrear, daemon=True, name="recursos-kpi")
            self.hilo.start()

    def cerrar(self):
        """Detiene el muestreador cuando finaliza Flask."""
        self.detener.set()
        if self.hilo:
            self.hilo.join(timeout=2)

    def _muestrear(self):
        """Calcula el uso de CPU y RAM en intervalos regulares."""
        anterior = None
        while not self.detener.is_set():
            try:
                actual = tiempos_cpu()
                if anterior:
                    inactivo, total = (nuevo - previo for nuevo, previo in zip(actual, anterior))
                    if total > 0:
                        cpu = round(100 * max(0, min(1, 1 - inactivo / total)), 2)
                        muestra = {"fecha": time(), "cpu_pct": cpu, **ram()}
                        with self.lock:
                            self.muestras.append(muestra)
                            self.error = ""
                anterior = actual
            except OSError:
                with self.lock:
                    self.error = "Windows no devolvió una muestra de CPU o RAM."
            if self.detener.wait(self.intervalo):
                return

    def estado(self):
        """Devuelve una copia de las muestras y el estado de la medición."""
        with self.lock:
            return {"muestras": list(self.muestras), "error": self.error,
                    "intervalo": self.intervalo}

