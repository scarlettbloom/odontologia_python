"""Clasificación de intenciones y extracción de entidades en español."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta

from django.utils import timezone


def _normalizar(texto: str) -> str:
    texto = (texto or "").lower().strip()
    texto = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texto)


INTENCIONES = {
    "saludo": [
        r"\bhola\b", r"\bbuenas\b", r"\bbuenos dias\b", r"\bbuenas tardes\b",
        r"\bbuenas noches\b", r"\bhey\b", r"\bque tal\b", r"\bsaludos\b",
    ],
    "despedida": [
        r"\badios\b", r"\bchao\b", r"\bhasta luego\b", r"\bgracias\b", r"\bnada mas\b",
        r"\beso es todo\b", r"\bhasta pronto\b",
    ],
    "servicios": [
        r"\bservicios?\b", r"\btratamientos?\b", r"\bprecios?\b", r"\bcostos?\b",
        r"\bcatalogo\b", r"\bque ofrecen\b", r"\bque hacen\b", r"\btarifas?\b",
        r"\blimpieza dental\b", r"\bortodoncia\b", r"\bendodoncia\b",
    ],
    "agendar": [
        r"\bagenda(?:r|me|nos)?\b", r"\bcita\b", r"\breservar\b", r"\bsacar cita\b",
        r"\bpedir cita\b", r"\bprogramar\b", r"\bquiero una cita\b",
        r"\bnecesito una cita\b", r"\bdisponibilidad\b",
    ],
    "mis_citas": [
        r"\bmis citas\b", r"\bver citas\b", r"\bcitas agendadas\b",
        r"\bproximas citas\b", r"\bestado de (mi |la )?cita\b",
        r"\btengo cita\b", r"\bconsultar (mis )?citas\b",
    ],
    "cancelar": [
        r"\bcancelar\b", r"\banular\b", r"\bcancelacion\b",
    ],
    "navegacion": [
        r"\bcomo\b.*\b(agendar|usar|navegar|entrar|ver|cancelar|editar|filtrar)\b",
        r"\bayuda\b", r"\bguia\b", r"\binstrucciones\b", r"\btutorial\b",
        r"\bdonde\b", r"\bcomo funciona\b", r"\bpasos\b",
    ],
    "contacto": [
        r"\bcontacto\b", r"\btelefono\b", r"\bwhatsapp\b", r"\bdireccion\b",
        r"\bubicacion\b", r"\bhorario\b", r"\bcorreo\b", r"\bemail\b",
    ],
    "perfil": [
        r"\bperfil\b", r"\bmi cuenta\b", r"\beditar perfil\b", r"\bdatos personales\b",
    ],
}


def detectar_intencion(texto: str, estado: dict | None = None) -> str:
    """Devuelve la intención dominante. Respeta flujos multi-turno en curso."""
    estado = estado or {}
    flujo = estado.get("flujo")
    if flujo == "agendar" and estado.get("paso") in {"paciente", "servicio", "fecha", "confirmar"}:
        norm = _normalizar(texto)
        if re.search(r"\b(cancelar|olvidalo|no quiero|salir|abortar)\b", norm):
            return "cancelar_flujo"
        return "continuar_agendar"
    if flujo == "cancelar" and estado.get("paso") == "elegir":
        return "continuar_cancelar"

    norm = _normalizar(texto)
    puntuaciones = []
    for nombre, patrones in INTENCIONES.items():
        score = sum(1 for p in patrones if re.search(p, norm))
        if score:
            puntuaciones.append((score, nombre))
    if not puntuaciones:
        return "desconocido"
    # Si hay intención de agendar junto con servicios/catálogo, priorizar agendar
    nombres = {n for _, n in puntuaciones}
    if "agendar" in nombres and "servicios" in nombres:
        return "agendar"
    puntuaciones.sort(key=lambda x: (-x[0], x[1]))
    return puntuaciones[0][1]


def extraer_hora(texto: str) -> tuple[int, int] | None:
    norm = _normalizar(texto)
    m = re.search(r"\b(\d{1,2})\s*:\s*(\d{2})\s*(am|pm|a\.?m\.?|p\.?m\.?)?\b", norm)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        ampm = (m.group(3) or "").replace(".", "")
        if ampm.startswith("p") and h < 12:
            h += 12
        if ampm.startswith("a") and h == 12:
            h = 0
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return h, mi
    m = re.search(r"\b(\d{1,2})\s*(am|pm|a\.?m\.?|p\.?m\.?)\b", norm)
    if m:
        h = int(m.group(1))
        ampm = m.group(2).replace(".", "")
        if ampm.startswith("p") and h < 12:
            h += 12
        if ampm.startswith("a") and h == 12:
            h = 0
        return h, 0
    m = re.search(r"\ba\s+las?\s+(\d{1,2})\b", norm)
    if m:
        return int(m.group(1)), 0
    return None


def extraer_fecha(texto: str) -> datetime | None:
    """Intenta obtener una fecha (y opcionalmente hora) a partir del mensaje."""
    norm = _normalizar(texto)
    ahora = timezone.now()
    hora = extraer_hora(texto)

    if re.search(r"\bhoy\b", norm):
        base = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    elif re.search(r"\bmanana\b", norm):
        base = (ahora + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif re.search(r"\bpasado manana\b", norm):
        base = (ahora + timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", norm)
        if m:
            d, mo = int(m.group(1)), int(m.group(2))
            anio = int(m.group(3)) if m.group(3) else ahora.year
            if anio < 100:
                anio += 2000
            try:
                base = datetime(anio, mo, d)
            except ValueError:
                return None
        else:
            m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", norm)
            if m:
                try:
                    base = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                except ValueError:
                    return None
            else:
                dias = {
                    "lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3,
                    "viernes": 4, "sabado": 5, "domingo": 6,
                }
                base = None
                for nombre, weekday in dias.items():
                    if re.search(rf"\b{nombre}\b", norm):
                        delta = (weekday - ahora.weekday()) % 7
                        if delta == 0:
                            delta = 7
                        base = (ahora + timedelta(days=delta)).replace(
                            hour=0, minute=0, second=0, microsecond=0
                        )
                        break
                if base is None:
                    return None

    if hora:
        return base.replace(hour=hora[0], minute=hora[1], second=0, microsecond=0)
    return base


def coincidir_servicio(texto: str, servicios) -> object | None:
    """Busca el servicio más parecido por nombre (o por número de lista)."""
    norm = _normalizar(texto)
    m = re.search(r"\b(?:servicio\s*)?#?(\d+)\b", norm) or re.fullmatch(r"\s*(\d+)\s*", texto or "")
    if m:
        idx = int(m.group(1))
        lista = list(servicios)
        if 1 <= idx <= len(lista):
            return lista[idx - 1]
        for s in lista:
            if s.pk == idx:
                return s

    mejor, mejor_score = None, 0
    for s in servicios:
        nombre = _normalizar(s.nombre)
        if not nombre:
            continue
        if nombre in norm or norm in nombre:
            score = len(nombre)
            if score > mejor_score:
                mejor, mejor_score = s, score
            continue
        tokens = [t for t in nombre.split() if len(t) > 2]
        hits = sum(1 for t in tokens if t in norm)
        if hits and hits >= max(1, len(tokens) // 2) and hits > mejor_score:
            mejor, mejor_score = s, hits
    return mejor
