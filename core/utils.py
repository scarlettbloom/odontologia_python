from django.contrib import messages


def url_panel(rol):
    """Redirección según rol (match($users->rol) del sistema original)."""
    return {"administrador": "/admin/citas", "empleado": "/empleado/citas", "cliente": "/cliente/citas"}.get(str(rol), "/")


def flash_ok(request, texto):
    messages.success(request, texto)


def flash_error(request, texto):
    messages.error(request, texto)


def parse_fecha(texto):
    """'2026-10-30' -> date (o None si vacío/ inválido)."""
    from datetime import date

    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def parse_entero(texto):
    try:
        return int(texto) if texto not in (None, "") else None
    except ValueError:
        return None


def parse_decimal(texto):
    from decimal import Decimal, InvalidOperation

    try:
        return Decimal(texto) if texto not in (None, "") else None
    except InvalidOperation:
        return None


def parse_datetime_local(texto):
    """Valor de <input type=datetime-local> ('2026-10-30T09:00')."""
    from datetime import datetime

    from core.exceptions import BusinessError

    try:
        return datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        raise BusinessError("La fecha y hora de la cita no son válidas.")


def fmt_dt(dt):
    return dt.strftime("%d/%m/%Y %H:%M") if dt else "-"


def fmt_dt_12(dt):
    return f"{dt:%d/%m/%Y} {dt.strftime('%I:%M %p').lstrip('0')}" if dt else "-"
