"""ReporteService + PdfService + ExcelService: PDF con ReportLab (antes iText 7) y Excel con openpyxl (antes Apache POI)."""
import io
from datetime import datetime

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.utils import fmt_dt_12

CLINICA = "ODONTOLOGÍA DR. WILSON MONTENEGRO"
DIRECCION = "Dg. 84 #79 - 36, Engativa, Bogota, Cundinamarca, Colombia"
TELEFONO = "3185377946"
CONTACTO = f"Dirección: {DIRECCION}  ·  Tel: {TELEFONO}"
AZUL = colors.Color(13 / 255, 110 / 255, 253 / 255)
AZUL_SUAVE = colors.Color(232 / 255, 242 / 255, 254 / 255)
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def filtros(**pares):
    """Criterios aplicados, descartando vacíos (ReporteService.filtros)."""
    return {k: str(v) for k, v in pares.items() if v not in (None, "")}


def moneda(valor):
    return "$ " + f"{valor:,.0f}".replace(",", ".")


def generar_pdf(titulo, encabezados, filas, criterios=None):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm, title=titulo)
    est = getSampleStyleSheet()
    banner = ParagraphStyle("b", parent=est["Title"], textColor=colors.white, backColor=AZUL, fontSize=18, leading=26)
    el = [Paragraph(CLINICA, banner),
          Paragraph(CONTACTO, est["Normal"]),
          Paragraph(titulo, est["Heading2"]),
          Paragraph(f"Generado: {datetime.now():%d/%m/%Y %H:%M}", est["Normal"])]
    if criterios:
        el.append(Paragraph("Filtros: " + " · ".join(f"<b>{k}</b>: {v}" for k, v in criterios.items()), est["Normal"]))
    el.append(Spacer(1, 12))
    celda = ParagraphStyle("c", parent=est["Normal"], fontSize=8, leading=10)
    datos = [[Paragraph(f"<b>{h}</b>", ParagraphStyle("h", parent=celda, textColor=colors.white)) for h in encabezados]]
    datos += [[Paragraph(str(c if c is not None else "-"), celda) for c in fila] for fila in filas]
    if not filas:
        datos.append([Paragraph("Sin registros para los filtros aplicados.", celda)] + [""] * (len(encabezados) - 1))
    tabla = Table(datos, repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, AZUL_SUAVE]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    el.append(tabla)
    doc.build(el)
    return buf.getvalue()


def generar_excel(titulo, encabezados, filas, criterios=None):
    wb = Workbook()
    ws = wb.active
    ws.title = titulo[:31]
    n = max(len(encabezados), 2)
    borde = Side(style="thin", color="BBBBBB")
    ws.append([CLINICA])
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
    ws["A1"].font, ws["A1"].alignment = Font(bold=True, size=14, color="FFFFFF"), Alignment(horizontal="center")
    ws["A1"].fill = PatternFill("solid", fgColor="0D6EFD")
    ws.append([CONTACTO])
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n)
    ws["A2"].alignment = Alignment(horizontal="center", wrap_text=True)
    ws.append([titulo])
    ws["A3"].font = Font(bold=True, size=12)
    ws.append([f"Generado: {datetime.now():%d/%m/%Y %H:%M}"])
    for k, v in (criterios or {}).items():
        ws.append([k, v])
    ws.append([])
    ws.append(list(encabezados))
    for c in ws[ws.max_row]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0D6EFD")
        c.border = Border(top=borde, bottom=borde, left=borde, right=borde)
    for fila in filas:
        ws.append([c if c is not None else "-" for c in fila])
        for c in ws[ws.max_row]:
            c.border = Border(top=borde, bottom=borde, left=borde, right=borde)
    for i, h in enumerate(encabezados, 1):
        ancho = max([len(str(h))] + [len(str(f[i - 1])) for f in filas if i <= len(f)]) + 3
        ws.column_dimensions[get_column_letter(i)].width = min(ancho, 60)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def respuesta_reporte(formato, titulo, encabezados, filas, criterios, nombre):
    es_pdf = formato.lower() == "pdf"
    contenido = (generar_pdf if es_pdf else generar_excel)(titulo, encabezados, filas, criterios)
    r = HttpResponse(contenido, content_type="application/pdf" if es_pdf else MIME_XLSX)
    r["Content-Disposition"] = f'attachment; filename="{nombre}.{"pdf" if es_pdf else "xlsx"}"'
    return r


# ── Factura de una cita ─────────────────────────────────────────────
def _filas_factura(cita):
    u = cita.cliente.usuario if cita.cliente and cita.cliente.usuario else None
    return [
        ("Factura N.", f"FAC-{cita.pk}"), ("Paciente", u.name if u else "-"), ("Correo", u.email if u else "-"),
        ("Servicio", cita.servicio.nombre if cita.servicio else "-"),
          ("Doctor", cita.doctor.nombre_completo if cita.doctor else "-"),
        ("Precio", moneda(cita.servicio.costo) if cita.servicio else "-"),
        ("Fecha Entrada", fmt_dt_12(cita.fecha_entrada)),
        ("Estado", cita.estado)]


OBS = "Este documento certifica la programacion y/o atencion de la cita odontologica registrada en el sistema."


def pdf_cita(cita):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Cita {cita.pk}")
    est = getSampleStyleSheet()
    banner = ParagraphStyle("b", parent=est["Title"], textColor=colors.white, backColor=AZUL, fontSize=18, leading=26)
    t = Table(_filas_factura(cita), colWidths=[5 * cm, 11 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), colors.Color(217 / 255, 234 / 255, 247 / 255)),
                           ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]))
    doc.build([Paragraph("ODONTOLOGIA DR. WILSON MONTENEGRO", banner), Spacer(1, 6),
               Paragraph(CONTACTO, est["Normal"]), Spacer(1, 6),
               Paragraph("<b>Factura de Atencion Odontologica</b>", est["Heading3"]), Spacer(1, 10), t,
               Spacer(1, 15), Paragraph(f"<b>Observacion:</b> {OBS}", est["Normal"])])
    return buf.getvalue()


def excel_factura(cita):
    wb = Workbook()
    ws = wb.active
    ws.title = "Factura"
    for texto in ("ODONTOLOGIA DR. WILSON MONTENEGRO", "Factura de Atencion Odontologica"):
        ws.append([texto])
        c = ws.cell(row=ws.max_row, column=1)
        c.font, c.fill = Font(bold=True, size=14, color="FFFFFF"), PatternFill("solid", fgColor="4169E1")
        ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=2)
        c.alignment = Alignment(horizontal="center")
    ws.append([CONTACTO])
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=2)
    ws.cell(row=ws.max_row, column=1).alignment = Alignment(horizontal="center", wrap_text=True)
    for etiqueta, valor in _filas_factura(cita):
        ws.append([etiqueta, valor])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=1).fill = PatternFill("solid", fgColor="D9EAF7")
    ws.append(["Observacion: certifica la programacion/atencion de la cita odontologica registrada."])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 18, 45
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
