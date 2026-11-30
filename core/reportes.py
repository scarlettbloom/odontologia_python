"""ReporteService + PdfService + ExcelService: PDF con ReportLab (antes iText 7) y Excel con openpyxl (antes Apache POI)."""
import io
from datetime import datetime

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import DataPoint
from openpyxl.chart.shapes import GraphicalProperties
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


def generar_excel_estadisticas(titulo, encabezados, filas, criterios=None, detalle_citas=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Estadísticas"
    ws.sheet_view.showGridLines = True
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.orientation = "landscape"

    borde = Side(style="thin", color="BBBBBB")
    ws.append([CLINICA])
    ws.merge_cells("A1:F1")
    ws["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    ws["A1"].fill = PatternFill("solid", fgColor="1F4E78")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.append([CONTACTO])
    ws.merge_cells("A2:F2")
    ws["A2"].alignment = Alignment(horizontal="center", wrap_text=True)
    ws.append([titulo])
    ws.merge_cells("A3:F3")
    ws["A3"].font = Font(bold=True, size=15, color="1F4E78")
    ws["A3"].alignment = Alignment(horizontal="center")
    ws.append([f"Generado: {datetime.now():%d/%m/%Y %H:%M}"])
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=6)
    ws["A4"].alignment = Alignment(horizontal="right")
    ws["A4"].font = Font(size=9, color="666666")

    fila_criterios = ws.max_row + 1
    for k, v in (criterios or {}).items():
        ws.append([k, v])
    encabezado_fila = ws.max_row + 1
    ws.append(list(encabezados))
    for c in (ws.cell(encabezado_fila, 1), ws.cell(encabezado_fila, 2)):
        c.font = Font(bold=True, color="FFFFFF", size=11)
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = Border(top=borde, bottom=borde, left=borde, right=borde)
    ws.row_dimensions[encabezado_fila].height = 22

    for fila in filas:
        ws.append(list(fila))

    ultima_fila_resumen = ws.max_row
    for fila in ws.iter_rows(min_row=encabezado_fila, max_row=ultima_fila_resumen, min_col=1, max_col=2):
        for c in fila:
            c.border = Border(top=borde, bottom=borde, left=borde, right=borde)

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 3
    for col in ("D", "E", "F", "G", "H", "I", "J", "K"):
        ws.column_dimensions[col].width = 14

    # Resaltar visualmente cada tipo de indicador.
    for fila in range(encabezado_fila + 1, ultima_fila_resumen + 1):
        etiqueta = str(ws.cell(fila, 1).value)
        if etiqueta == "Ingresos (citas atendidas)":
            for col in (1, 2):
                c = ws.cell(fila, col)
                c.font = Font(bold=True)
                c.fill = PatternFill("solid", fgColor="D1E7DD")
            ws.cell(fila, 2).alignment = Alignment(horizontal="right")
            ws.cell(fila, 2).number_format = '"$"#,##0.00'
        else:
            ws.cell(fila, 2).alignment = Alignment(horizontal="center")
            ws.cell(fila, 2).font = Font(bold=True)

    # Gráfico de barras exclusivo para las cantidades de citas.
    grafico = BarChart()
    grafico.type = "col"
    grafico.style = 10
    grafico.title = "Cantidad de citas por estado"
    grafico.y_axis.title = "Número de citas"
    grafico.height = 9
    grafico.width = 15
    grafico.y_axis.majorGridlines = None
    colores = ["0D6EFD", "FFC107", "198754", "DC3545"]
    datos = Reference(ws, min_col=2, min_row=encabezado_fila + 1, max_row=encabezado_fila + 4)
    categorias = Reference(ws, min_col=1, min_row=encabezado_fila + 1, max_row=encabezado_fila + 4)
    grafico.add_data(datos, titles_from_data=False, from_rows=False)
    grafico.set_categories(categorias)
    grafico.dataLabels = DataLabelList()
    grafico.dataLabels.showVal = True
    grafico.dataLabels.showLegendKey = False
    grafico.dataLabels.showCatName = False
    grafico.dataLabels.showSerName = False
    grafico.dataLabels.dLblPos = "inEnd"
    grafico.dataLabels.position = "inEnd"
    grafico.dataLabels.delete = False
    grafico.legend = None
    grafico.gapWidth = 55
    colores = ["0D6EFD", "FFC107", "198754", "DC3545"]
    grafico.series[0].data_points = [
        DataPoint(idx=i, spPr=GraphicalProperties(solidFill=color))
        for i, color in enumerate(colores)
    ]
    fila_detalle_titulo = max(ultima_fila_resumen + 3, encabezado_fila + 23)
    ws.add_chart(grafico, "D7")

    ws.merge_cells(start_row=fila_detalle_titulo, start_column=1, end_row=fila_detalle_titulo, end_column=5)
    titulo_detalle = ws.cell(fila_detalle_titulo, 1, "Detalle de ingresos por cita atendida")
    titulo_detalle.font = Font(bold=True, size=12, color="FFFFFF")
    titulo_detalle.fill = PatternFill("solid", fgColor="1F4E78")
    titulo_detalle.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[fila_detalle_titulo].height = 22

    fila_encabezado_detalle = fila_detalle_titulo + 1
    encabezados_detalle = ["ID cita", "Fecha", "Paciente", "Servicio", "Precio individual"]
    for col, encabezado in enumerate(encabezados_detalle, 1):
        celda = ws.cell(fila_encabezado_detalle, col, encabezado)
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="5B9BD5")
        celda.alignment = Alignment(horizontal="center", vertical="center")
        celda.border = Border(top=borde, bottom=borde, left=borde, right=borde)

    primera_fila_detalle = fila_encabezado_detalle + 1
    for num_fila, detalle in enumerate(detalle_citas or [], primera_fila_detalle):
        for col, valor in enumerate(detalle, 1):
            celda = ws.cell(num_fila, col, valor)
            celda.border = Border(top=borde, bottom=borde, left=borde, right=borde)
            if col == 2:
                celda.number_format = "dd/mm/yyyy hh:mm"
            elif col == 5:
                celda.number_format = '"$"#,##0.00'
                celda.alignment = Alignment(horizontal="right")
        if (num_fila - primera_fila_detalle) % 2:
            for col in range(1, 6):
                ws.cell(num_fila, col).fill = PatternFill("solid", fgColor="EAF2F8")

    ultima_fila_detalle = primera_fila_detalle + len(detalle_citas or []) - 1
    fila_total = max(primera_fila_detalle, ultima_fila_detalle + 1)
    ws.cell(fila_total, 4, "Total de ingresos detallados")
    ws.cell(fila_total, 5, f"=SUM(E{primera_fila_detalle}:E{ultima_fila_detalle})" if detalle_citas else "=0")
    for col in (4, 5):
        celda = ws.cell(fila_total, col)
        celda.font = Font(bold=True)
        celda.fill = PatternFill("solid", fgColor="D1E7DD")
        celda.border = Border(top=borde, bottom=borde, left=borde, right=borde)
    ws.cell(fila_total, 5).number_format = '"$"#,##0.00'
    ws.cell(fila_total, 5).alignment = Alignment(horizontal="right")

    ws.column_dimensions["A"].width = 13
    ws.column_dimensions["B"].width = 21
    ws.column_dimensions["C"].width = 28
    ws.column_dimensions["D"].width = 28
    ws.column_dimensions["E"].width = 21
    ws.print_area = f"A1:K{fila_total}"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def respuesta_estadisticas(formato, titulo, encabezados, filas, criterios, nombre, detalle_citas=None):
    es_pdf = formato.lower() == "pdf"
    if es_pdf:
        contenido = generar_pdf(titulo, encabezados, filas, criterios)
        content_type = "application/pdf"
        extension = "pdf"
    else:
        contenido = generar_excel_estadisticas(titulo, encabezados, filas, criterios, detalle_citas)
        content_type = MIME_XLSX
        extension = "xlsx"
    r = HttpResponse(contenido, content_type=content_type)
    r["Content-Disposition"] = f'attachment; filename="{nombre}.{extension}"'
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
