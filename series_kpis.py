"""Series de cumplimiento calculadas con las mismas mediciones del chatbot."""
from bisect import bisect_right
from datetime import timedelta

from bot_kpis import CALCULOS, OBJETIVOS_KPI, Periodo, fecha, resumen_mediciones


def cortes(periodo, grano):
    """Divide el período en intervalos de hora, día o semana."""
    inicio = periodo.inicio
    limites = [inicio]
    while inicio < periodo.fin:
        if grano == "hora":
            siguiente = inicio.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        elif grano == "dia":
            siguiente = inicio + timedelta(days=1)
        else:
            siguiente = inicio + timedelta(days=7 - inicio.weekday())
        inicio = min(siguiente, periodo.fin)
        limites.append(inicio)
    return limites


def agrupar(mediciones, campo, limites):
    """Distribuye las mediciones en intervalos y calcula su cumplimiento."""
    grupos = [[] for _ in limites[1:]]
    for medicion in mediciones:
        marca = fecha(medicion.fila[campo])
        if marca and limites[0] <= marca < limites[-1]:
            grupos[bisect_right(limites, marca) - 1].append(medicion)
    return [resumen_mediciones(grupo) for grupo in grupos]


def objetivos(kpis, severidad=None):
    """Agrupa las severidades que comparten una meta para graficarlas."""
    referencias = {}
    for kpi in kpis:
        for nivel, meta in OBJETIVOS_KPI[kpi].items():
            if severidad is None or nivel == severidad:
                referencias.setdefault(meta, []).append(f"{kpi} {nivel}")
    return [{"objetivo": meta, "alcance": ", ".join(niveles)}
            for meta, niveles in sorted(referencias.items(), reverse=True)]


def tendencia(bot, ultima):
    """Construye la serie temporal con los filtros de la consulta."""
    periodo = ultima["periodo"]
    grano = periodo.grano
    if not grano:
        duracion = periodo.fin - periodo.inicio
        grano = "hora" if duracion <= timedelta(days=1) else "dia" if duracion <= timedelta(days=7) else "semana"
    limites = cortes(periodo, grano)
    puntos = []
    por_kpi = {kpi: [] for kpi in ultima["consulta"]["kpis"]}
    for kpi, medicion in ultima["mediciones"]:
        por_kpi[kpi].append(medicion)
    for kpi, mediciones in por_kpi.items():
        for i, resumen in enumerate(agrupar(mediciones, bot.campo_kpi(kpi), limites)):
            inicio, fin = limites[i:i + 2]
            etiqueta = (f"{inicio:%d/%m %H:%M}" if grano == "hora"
                        else f"{inicio:%d/%m}" if grano == "dia"
                        else f"{inicio:%d/%m}–{fin - timedelta(microseconds=1):%d/%m}")
            puntos.append({"inicio": inicio.isoformat(), "tramo": etiqueta, "kpi": kpi,
                           "porcentaje": resumen["porcentaje"], "evaluables": resumen["evaluables"]})
    return {"grano": grano, "puntos": puntos,
            "objetivos": objetivos(por_kpi, ultima["consulta"].get("severidad"))}


def resumen_semanal(bot, lunes):
    """Tres semanas completas anteriores al lunes de la semana actual."""
    limites = [lunes - timedelta(weeks=n) for n in (3, 2, 1, 0)]
    filas = []
    for i, inicio in enumerate(limites[:-1]):
        iso = inicio.isocalendar()
        filas.append({"semana": f"{iso.year} · Semana {iso.week:02}",
                      "inicio": inicio.strftime("%d/%m/%Y"),
                      "fin": (limites[i + 1] - timedelta(days=1)).strftime("%d/%m/%Y")})
    periodo = Periodo(limites[0], limites[-1], "Tres semanas completas")
    for kpi in CALCULOS:
        mediciones, _, campo = bot.medir(kpi, periodo)
        for fila, resultado in zip(filas, agrupar(mediciones, campo, limites)):
            fila[kpi] = resultado["porcentaje"]
    return filas

