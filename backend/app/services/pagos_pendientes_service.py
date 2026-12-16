"""Servicio de dominio (SRP) para Bandeja Unificada Por Pagar y Excel (.xlsx) con Validación Select."""
import csv
import io
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    AuditLog,
    DetalleNominaMasiva,
    EstadoReembolso,
    NominaMasiva,
    PagoReembolso,
    SolicitudBeneficio,
    SolicitudReembolso,
    User,
)
from app.schemas.finanzas import (
    ImportarExcelPagoDetalleOut,
    ImportarExcelPagosOut,
    PagoPendienteItemOut,
    PagosPendientesResumenOut,
)


def _norm_header(raw: object) -> str:
    txt = str(raw or "").strip().lower()
    reemplazos = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n"}
    for k, v in reemplazos.items():
        txt = txt.replace(k, v)
    return re.sub(r"[^a-z0-9]", "", txt)


def _normalizar_estado_excel(raw: object) -> str:
    txt = str(raw or "").strip().upper()
    txt_norm = re.sub(r"[\s\-]+", "_", txt)
    if txt_norm in ("PAGADO", "PAGADA", "LIQUIDADO", "LIQUIDADA", "OK", "TRANSFERIDO"):
        return "PAGADO"
    if txt_norm in ("REBOTADO", "REBOTE", "RECHAZADO", "FALLIDO", "DEVUELTO", "OBSERVADO"):
        return "REBOTADO"
    if txt_norm in ("POR_PAGAR", "PENDIENTE", "PENDIENTE_PAGO", "EMITIDO", ""):
        return "POR_PAGAR"
    return txt_norm


class PagosPendientesService:
    """Consolida todas las cuentas Por Pagar (Masivos, Beneficios y Reembolsos) y gestiona su ciclo .xlsx."""

    ESTADOS_PERMITIDOS_SELECT = ("POR_PAGAR", "PAGADO", "REBOTADO")

    @classmethod
    async def listar_pagos_pendientes(
        cls,
        db: AsyncSession,
        nomina_id: Optional[int] = None,
        tipo: Optional[str] = None,
    ) -> PagosPendientesResumenOut:
        tipo_filtro = (tipo or "").strip().upper()
        items: List[PagoPendienteItemOut] = []

        # 1. Cuentas de Nóminas Masivas pendientes o rebotadas (Invierno / Navidad)
        if not tipo_filtro or tipo_filtro == "MASIVO":
            stmt_mas = (
                select(DetalleNominaMasiva, NominaMasiva)
                .join(NominaMasiva, DetalleNominaMasiva.nomina_id == NominaMasiva.id)
                .where(
                    DetalleNominaMasiva.cumple_antiguedad == True,  # noqa: E712
                    DetalleNominaMasiva.estado_pago.in_(("PENDIENTE_PAGO", "REBOTADO", "EMITIDO")),
                )
                .order_by(NominaMasiva.id.asc(), DetalleNominaMasiva.nombre_completo.asc())
            )
            if nomina_id is not None:
                stmt_mas = stmt_mas.where(NominaMasiva.id == nomina_id)
            rows_mas = (await db.execute(stmt_mas)).all()

            socio_ids_mas = [d.socio_id for d, _ in rows_mas if d.socio_id]
            email_mas: Dict[int, str] = {}
            if socio_ids_mas:
                u_rows = (
                    await db.execute(select(User.id, User.email).where(User.id.in_(socio_ids_mas)))
                ).all()
                email_mas = {int(uid): str(em or "") for uid, em in u_rows}

            for det, nom in rows_mas:
                est_ui = "REBOTADO" if det.estado_pago == "REBOTADO" else "POR_PAGAR"
                items.append(
                    PagoPendienteItemOut(
                        id_registro=f"MAS-{det.id}",
                        origen_tipo="MASIVO",
                        nomina_masiva_id=nom.id,
                        codigo_lote=nom.codigo or f"NOM-{nom.id:04d}",
                        tipo_solicitud=f"Bono {nom.tipo_bono.capitalize()} ({nom.periodo})",
                        socio_id=det.socio_id,
                        socio_rut=det.rut,
                        socio_nombre=det.nombre_completo,
                        socio_email=email_mas.get(det.socio_id, "") if det.socio_id else "",
                        departamento=det.departamento or "Municipalidad de Peralillo",
                        monto_clp=int(det.monto or 0),
                        estado_pago=est_ui,
                        nro_comprobante_banco=det.numero_cheque or "",
                        observacion_pago=(getattr(det, "observacion_pago", None) or "").strip(),
                        fecha_aprobacion=nom.created_at.strftime("%Y-%m-%d") if nom.created_at else "",
                    )
                )

        # 2. Beneficios individuales aprobados esperando pago (no vinculados a nómina masiva)
        if nomina_id is None and (not tipo_filtro or tipo_filtro == "BENEFICIO"):
            stmt_ben = (
                select(SolicitudBeneficio)
                .options(selectinload(SolicitudBeneficio.socio))
                .where(
                    SolicitudBeneficio.estado == "APROBADO",
                    SolicitudBeneficio.nomina_masiva_id.is_(None),
                )
                .order_by(SolicitudBeneficio.id.asc())
            )
            rows_ben = (await db.scalars(stmt_ben)).all()
            for sb in rows_ben:
                obs = (sb.observaciones_admin or "").strip()
                es_rebote = "[REBOTADO]" in obs.upper()
                socio = sb.socio
                items.append(
                    PagoPendienteItemOut(
                        id_registro=f"BEN-{sb.id}",
                        origen_tipo="BENEFICIO",
                        nomina_masiva_id=None,
                        codigo_lote=f"BEN-{sb.id:04d}",
                        tipo_solicitud=sb.titulo_bono,
                        socio_id=sb.socio_id,
                        socio_rut=socio.rut if socio else "",
                        socio_nombre=socio.nombre_completo if socio else "Socio",
                        socio_email=socio.email if socio else "",
                        departamento=(socio.departamento or "") if socio else "",
                        monto_clp=int(sb.monto_calculado or 0),
                        estado_pago="REBOTADO" if es_rebote else "POR_PAGAR",
                        nro_comprobante_banco=sb.numero_cheque or "",
                        observacion_pago=obs,
                        fecha_aprobacion=(
                            sb.fecha_revision.strftime("%Y-%m-%d")
                            if sb.fecha_revision
                            else (sb.created_at.strftime("%Y-%m-%d") if sb.created_at else "")
                        ),
                    )
                )

        # 3. Reembolsos médicos aprobados esperando pago
        if nomina_id is None and (not tipo_filtro or tipo_filtro == "REEMBOLSO"):
            stmt_rmb = (
                select(SolicitudReembolso)
                .options(selectinload(SolicitudReembolso.socio))
                .where(SolicitudReembolso.estado == EstadoReembolso.APROBADO)
                .order_by(SolicitudReembolso.id.asc())
            )
            rows_rmb = (await db.scalars(stmt_rmb)).all()
            for rmb in rows_rmb:
                obs = (getattr(rmb, "observacion_pago", None) or "").strip()
                es_rebote = "[REBOTADO]" in obs.upper() or "rebot" in obs.lower()
                socio = rmb.socio
                items.append(
                    PagoPendienteItemOut(
                        id_registro=f"RMB-{rmb.id}",
                        origen_tipo="REEMBOLSO",
                        nomina_masiva_id=None,
                        codigo_lote=rmb.codigo,
                        tipo_solicitud=f"Reembolso Médico ({rmb.tipo_prestacion.value if hasattr(rmb.tipo_prestacion, 'value') else rmb.tipo_prestacion})",
                        socio_id=rmb.socio_id,
                        socio_rut=socio.rut if socio else "",
                        socio_nombre=socio.nombre_completo if socio else "Socio",
                        socio_email=socio.email if socio else "",
                        departamento=(socio.departamento or "") if socio else "",
                        monto_clp=int(rmb.monto_reembolso or 0),
                        estado_pago="REBOTADO" if es_rebote else "POR_PAGAR",
                        nro_comprobante_banco="",
                        observacion_pago=obs,
                        fecha_aprobacion=(
                            rmb.fecha_revision.strftime("%Y-%m-%d")
                            if rmb.fecha_revision
                            else (rmb.created_at.strftime("%Y-%m-%d") if rmb.created_at else "")
                        ),
                    )
                )

        masivos = [i for i in items if i.origen_tipo == "MASIVO"]
        beneficios_ind = [i for i in items if i.origen_tipo == "BENEFICIO"]
        reembolsos = [i for i in items if i.origen_tipo == "REEMBOLSO"]

        return PagosPendientesResumenOut(
            total_pendientes=len(items),
            total_rebotados=sum(1 for i in items if i.estado_pago == "REBOTADO"),
            monto_total_por_pagar=sum(i.monto_clp for i in items),
            total_masivos=len(masivos),
            monto_masivos=sum(i.monto_clp for i in masivos),
            total_beneficios_ind=len(beneficios_ind),
            monto_beneficios_ind=sum(i.monto_clp for i in beneficios_ind),
            total_reembolsos=len(reembolsos),
            monto_reembolsos=sum(i.monto_clp for i in reembolsos),
            items=items,
        )

    @classmethod
    async def generar_excel_xlsx(
        cls,
        db: AsyncSession,
        nomina_id: Optional[int] = None,
        tipo: Optional[str] = None,
    ) -> Tuple[str, bytes]:
        """Genera un Excel .xlsx real con menú desplegable (DataValidation) en Estado_Pago."""
        resumen = await cls.listar_pagos_pendientes(db, nomina_id=nomina_id, tipo=tipo)

        wb = Workbook()
        ws = wb.active
        ws.title = "Pagos_Por_Pagar"
        ws.freeze_panes = "A2"

        headers = [
            "ID_Registro",
            "Origen_Lote",
            "Tipo_Solicitud",
            "RUN",
            "Nombre_Socio",
            "Correo_Institucional",
            "Departamento",
            "Monto_CLP",
            "Estado_Pago",
            "Nro_Comprobante_Banco",
            "Observacion_Rebote",
        ]

        header_fill = PatternFill(start_color="0C2B45", end_color="0C2B45", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        editable_header_fill = PatternFill(start_color="006799", end_color="006799", fill_type="solid")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )

        for col_idx, titulo in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=titulo)
            cell.fill = editable_header_fill if col_idx >= 9 else header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
        ws.row_dimensions[1].height = 24

        row_idx = 2
        for item in resumen.items:
            ws.cell(row=row_idx, column=1, value=item.id_registro)
            ws.cell(row=row_idx, column=2, value=item.codigo_lote)
            ws.cell(row=row_idx, column=3, value=item.tipo_solicitud)
            ws.cell(row=row_idx, column=4, value=item.socio_rut)
            ws.cell(row=row_idx, column=5, value=item.socio_nombre)
            ws.cell(row=row_idx, column=6, value=item.socio_email)
            ws.cell(row=row_idx, column=7, value=item.departamento)

            c_monto = ws.cell(row=row_idx, column=8, value=int(item.monto_clp))
            c_monto.number_format = "$#,##0"
            c_monto.alignment = Alignment(horizontal="right", vertical="center")

            c_estado = ws.cell(row=row_idx, column=9, value=item.estado_pago)
            c_estado.alignment = Alignment(horizontal="center", vertical="center")
            c_estado.font = Font(name="Calibri", size=11, bold=True)

            ws.cell(row=row_idx, column=10, value=item.nro_comprobante_banco)
            ws.cell(row=row_idx, column=11, value=item.observacion_pago)

            for c_i in range(1, 12):
                ws.cell(row=row_idx, column=c_i).border = thin_border
            row_idx += 1

        last_data_row = max(2, row_idx - 1)
        if resumen.items:
            # Agregar Validación de Datos tipo lista desplegable (SELECT) en Excel sobre columna I (Estado_Pago)
            dv = DataValidation(
                type="list",
                formula1='"POR_PAGAR,PAGADO,REBOTADO"',
                allow_blank=False,
                showDropDown=False,
            )
            dv.promptTitle = "Seleccionar Estado de Pago"
            dv.prompt = "Elija PAGADO si se depositó con éxito, REBOTADO si rebotó la cuenta, o POR_PAGAR."
            dv.errorTitle = "Estado no válido"
            dv.error = "Seleccione exactamente POR_PAGAR, PAGADO o REBOTADO desde el listado."
            ws.add_data_validation(dv)
            dv.add(f"I2:I{last_data_row}")

            # Formato condicional por color para facilitar lectura visual en Excel
            green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
            green_font = Font(color="166534", bold=True)
            red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
            red_font = Font(color="991B1B", bold=True)
            amber_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
            amber_font = Font(color="92400E", bold=True)

            rango_estado = f"I2:I{last_data_row}"
            ws.conditional_formatting.add(
                rango_estado,
                CellIsRule(operator="equal", formula=['"PAGADO"'], fill=green_fill, font=green_font),
            )
            ws.conditional_formatting.add(
                rango_estado,
                CellIsRule(operator="equal", formula=['"REBOTADO"'], fill=red_fill, font=red_font),
            )
            ws.conditional_formatting.add(
                rango_estado,
                CellIsRule(operator="equal", formula=['"POR_PAGAR"'], fill=amber_fill, font=amber_font),
            )

            # Fila final de Totales
            total_row = last_data_row + 1
            ws.cell(row=total_row, column=1, value="TOTAL").font = Font(bold=True)
            ws.cell(
                row=total_row,
                column=5,
                value=f"{resumen.total_pendientes} cuenta(s) faltante(s) por pagar",
            ).font = Font(bold=True)
            c_tot = ws.cell(row=total_row, column=8, value=f"=SUM(H2:H{last_data_row})")
            c_tot.font = Font(bold=True, color="0C2B45")
            c_tot.number_format = "$#,##0"
            c_tot.alignment = Alignment(horizontal="right", vertical="center")
            for c_i in range(1, 12):
                cell_t = ws.cell(row=total_row, column=c_i)
                cell_t.fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
                cell_t.border = thin_border

        # Anchos recomendados por columna
        anchos = {
            1: 14,
            2: 20,
            3: 32,
            4: 15,
            5: 28,
            6: 28,
            7: 24,
            8: 15,
            9: 18,
            10: 24,
            11: 34,
        }
        for col_i, width in anchos.items():
            ws.column_dimensions[get_column_letter(col_i)].width = width

        # Hoja 2: Resumen e Instrucciones
        ws_info = wb.create_sheet(title="Resumen_y_Uso")
        filas_info = [
            ("CONTROL DE PAGOS MASIVOS Y SOLICITUDES POR PAGAR — BIENESTAR PERALILLO", ""),
            ("Fecha de emisión", date.today().isoformat()),
            ("Total cuentas faltantes por pagar", resumen.total_pendientes),
            ("Cuentas con rebote previo", resumen.total_rebotados),
            ("Monto total pendiente (CLP)", resumen.monto_total_por_pagar),
            ("Bonos Masivos (Invierno / Navidad)", f"{resumen.total_masivos} ({resumen.monto_masivos:,} CLP)"),
            ("Beneficios Individuales Aprobados", f"{resumen.total_beneficios_ind} ({resumen.monto_beneficios_ind:,} CLP)"),
            ("Reembolsos Médicos Aprobados", f"{resumen.total_reembolsos} ({resumen.monto_reembolsos:,} CLP)"),
            ("", ""),
            ("INSTRUCCIONES DE USO:", ""),
            ("Paso 1", "Abra la pestaña 'Pagos_Por_Pagar' y realice las transferencias bancarias."),
            ("Paso 2", "En la columna I ('Estado_Pago'), haga clic en la flecha desplegable y elija PAGADO o REBOTADO."),
            ("Paso 3", "Opcionalmente indique el N° de comprobante en columna J y el motivo de rebote en columna K."),
            ("Paso 4", "Guarde este mismo archivo .xlsx y súbalo en Finanzas -> Por Pagar (Excel Masivo)."),
            ("Paso 5", "Las cuentas marcadas REBOTADO o POR_PAGAR seguirán activas para descargar un nuevo Excel con las faltantes."),
        ]
        for r_idx, (k, v) in enumerate(filas_info, 1):
            c1 = ws_info.cell(row=r_idx, column=1, value=k)
            c2 = ws_info.cell(row=r_idx, column=2, value=v)
            if r_idx in (1, 10):
                c1.font = Font(bold=True, size=12, color="0C2B45")
            elif r_idx == 5:
                c1.font = Font(bold=True)
                c2.number_format = "$#,##0"
                c2.font = Font(bold=True, color="166534")
            else:
                c1.font = Font(bold=True)
        ws_info.column_dimensions["A"].width = 38
        ws_info.column_dimensions["B"].width = 68

        out_stream = io.BytesIO()
        wb.save(out_stream)
        out_bytes = out_stream.getvalue()

        sufijo = f"Lote_{nomina_id}" if nomina_id else date.today().isoformat()
        filename = f"Nomina_Por_Pagar_Bienestar_{sufijo}.xlsx"
        return filename, out_bytes

    @classmethod
    def _extraer_filas_archivo(
        cls, file_bytes: bytes, filename: str
    ) -> List[Dict[str, str]]:
        """Lee filas desde .xlsx (openpyxl) o .csv devolviendo diccionarios normalizados."""
        es_xlsx = filename.lower().endswith((".xlsx", ".xlsm")) or file_bytes[:2] == b"PK"
        filas_norm: List[Dict[str, str]] = []

        if es_xlsx:
            wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
            ws = wb["Pagos_Por_Pagar"] if "Pagos_Por_Pagar" in wb.sheetnames else wb.active
            todas_filas = list(ws.iter_rows(values_only=True))
            if len(todas_filas) < 2:
                return []
            headers = [_norm_header(h) for h in todas_filas[0]]
            for row in todas_filas[1:]:
                if not row:
                    continue
                dic = {
                    headers[idx]: ("" if idx >= len(row) or row[idx] is None else str(row[idx]).strip())
                    for idx in range(len(headers))
                    if headers[idx]
                }
                filas_norm.append(dic)
            return filas_norm

        try:
            texto = file_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = file_bytes.decode("latin-1")
        lineas = [l for l in texto.splitlines() if l.strip()]
        if len(lineas) < 2:
            return []
        sep = ";" if ";" in lineas[0] else ","
        reader = csv.DictReader(io.StringIO("\n".join(lineas)), delimiter=sep)
        for row in reader:
            dic = {_norm_header(k): (v or "").strip() for k, v in row.items() if k}
            filas_norm.append(dic)
        return filas_norm

    @classmethod
    async def importar_excel_pagos(
        cls,
        db: AsyncSession,
        file_bytes: bytes,
        filename: str,
        usuario: User,
        referencia_general: str = "",
        ip_origen: str = "127.0.0.1",
    ) -> ImportarExcelPagosOut:
        """Procesa un .xlsx/.csv subido marcando PAGADO o registrando REBOTADO/POR_PAGAR."""
        try:
            filas = cls._extraer_filas_archivo(file_bytes, filename or "pagos.xlsx")
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"No se pudo leer el archivo Excel/CSV ({exc}). Asegúrate de subir el archivo .xlsx generado desde Finanzas.",
            )

        if not filas:
            raise HTTPException(
                status_code=400,
                detail="El archivo no contiene filas válidas para procesar.",
            )

        ahora = datetime.now(timezone.utc)
        hoy_str = date.today().isoformat()
        hora_str = ahora.strftime("%H:%M")
        ref_gral = (referencia_general or "").strip()

        detalles_out: List[ImportarExcelPagoDetalleOut] = []
        nominas_tocadas_ids: set[int] = set()
        total_pagados = 0
        monto_pagado = 0
        total_rebotados = 0
        omitidos = 0
        leidas_validas = 0

        for fila in filas:
            id_reg = (
                fila.get("idregistro")
                or fila.get("id")
                or fila.get("registro")
                or ""
            ).strip().upper()
            if not id_reg or id_reg == "TOTAL":
                continue
            if not re.match(r"^(MAS|BEN|RMB)-\d+$", id_reg):
                continue

            leidas_validas += 1
            estado_rec = _normalizar_estado_excel(
                fila.get("estadopago") or fila.get("estado") or "POR_PAGAR"
            )
            comprobante = (
                fila.get("nrocomprobantebanco")
                or fila.get("comprobante")
                or fila.get("referenciapago")
                or ref_gral
                or ""
            ).strip()
            obs = (
                fila.get("observacionrebote")
                or fila.get("observacionorebote")
                or fila.get("observacion")
                or ""
            ).strip()

            pref, num_str = id_reg.split("-", 1)
            item_id = int(num_str)

            # ------------------------------------------------------------------
            # Caso 1: Línea de Nómina Masiva (MAS-{detalle_id})
            # ------------------------------------------------------------------
            if pref == "MAS":
                det = await db.get(DetalleNominaMasiva, item_id)
                if not det:
                    omitidos += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre="Desconocido",
                            monto_clp=0,
                            estado_recibido=estado_rec,
                            resultado="NO_ENCONTRADO",
                            observacion="Registro masivo no encontrado en base de datos.",
                        )
                    )
                    continue

                nominas_tocadas_ids.add(det.nomina_id)
                sb = (
                    await db.scalar(
                        select(SolicitudBeneficio).where(
                            SolicitudBeneficio.nomina_masiva_id == det.nomina_id,
                            SolicitudBeneficio.socio_id == det.socio_id,
                        )
                    )
                    if det.socio_id
                    else None
                )

                if estado_rec == "PAGADO":
                    if det.estado_pago != "PAGADO":
                        det.estado_pago = "PAGADO"
                        det.observacion_pago = obs or "Transferencia bancaria confirmada"
                        if comprobante:
                            det.numero_cheque = comprobante[:60]
                        if sb:
                            sb.estado = "LIQUIDADO"
                            sb.fecha_liquidacion = ahora
                            sb.liquidado_por_id = usuario.id
                            if comprobante:
                                sb.numero_cheque = comprobante[:60]
                        total_pagados += 1
                        monto_pagado += int(det.monto or 0)
                    else:
                        omitidos += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=det.nombre_completo,
                            monto_clp=int(det.monto or 0),
                            estado_recibido=estado_rec,
                            resultado="PAGADO",
                            observacion=obs or comprobante or "Pago masivo confirmado",
                        )
                    )
                elif estado_rec == "REBOTADO":
                    det.estado_pago = "REBOTADO"
                    det.observacion_pago = obs or "Transferencia rebotada / cuenta con observación bancaria"
                    if sb and sb.estado != "LIQUIDADO":
                        sb.estado = "APROBADO"
                        sb.observaciones_admin = f"[REBOTADO] {det.observacion_pago}"
                    total_rebotados += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=det.nombre_completo,
                            monto_clp=int(det.monto or 0),
                            estado_recibido=estado_rec,
                            resultado="REBOTADO",
                            observacion=det.observacion_pago,
                        )
                    )
                else:
                    det.estado_pago = "PENDIENTE_PAGO"
                    if obs:
                        det.observacion_pago = obs
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=det.nombre_completo,
                            monto_clp=int(det.monto or 0),
                            estado_recibido=estado_rec,
                            resultado="POR_PAGAR",
                            observacion=obs or "Se mantiene pendiente para el próximo lote.",
                        )
                    )
                continue

            # ------------------------------------------------------------------
            # Caso 2: Beneficio Individual Aprobado (BEN-{solicitud_id})
            # ------------------------------------------------------------------
            if pref == "BEN":
                sb = await db.scalar(
                    select(SolicitudBeneficio)
                    .options(selectinload(SolicitudBeneficio.socio))
                    .where(SolicitudBeneficio.id == item_id)
                )
                if not sb:
                    omitidos += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre="Desconocido",
                            monto_clp=0,
                            estado_recibido=estado_rec,
                            resultado="NO_ENCONTRADO",
                            observacion="Beneficio no encontrado.",
                        )
                    )
                    continue

                socio_nom = sb.socio.nombre_completo if sb.socio else "Socio"
                if estado_rec == "PAGADO":
                    if sb.socio_id == usuario.id:
                        omitidos += 1
                        detalles_out.append(
                            ImportarExcelPagoDetalleOut(
                                id_registro=id_reg,
                                socio_nombre=socio_nom,
                                monto_clp=int(sb.monto_calculado or 0),
                                estado_recibido=estado_rec,
                                resultado="OMITIDO_PROBIDAD",
                                observacion="Por probidad administrativa, otro directivo debe liquidar su propia solicitud.",
                            )
                        )
                        continue
                    if sb.estado != "LIQUIDADO":
                        sb.estado = "LIQUIDADO"
                        sb.fecha_liquidacion = ahora
                        sb.liquidado_por_id = usuario.id
                        sb.metodo_pago = sb.metodo_pago or "Transferencia"
                        sb.banco_emisor = sb.banco_emisor or "BancoEstado"
                        sb.numero_cheque = (comprobante or f"TRF-BEN-{sb.id:04d}")[:60]
                        if obs:
                            sb.observaciones_admin = obs
                        total_pagados += 1
                        monto_pagado += int(sb.monto_calculado or 0)
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=socio_nom,
                            monto_clp=int(sb.monto_calculado or 0),
                            estado_recibido=estado_rec,
                            resultado="PAGADO",
                            observacion=obs or sb.numero_cheque or "Liquidado",
                        )
                    )
                elif estado_rec == "REBOTADO":
                    motivo_reb = obs or "Transferencia rebotada en banco"
                    sb.observaciones_admin = f"[REBOTADO] {motivo_reb}"
                    total_rebotados += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=socio_nom,
                            monto_clp=int(sb.monto_calculado or 0),
                            estado_recibido=estado_rec,
                            resultado="REBOTADO",
                            observacion=motivo_reb,
                        )
                    )
                else:
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=socio_nom,
                            monto_clp=int(sb.monto_calculado or 0),
                            estado_recibido=estado_rec,
                            resultado="POR_PAGAR",
                            observacion=obs or "Se mantiene pendiente.",
                        )
                    )
                continue

            # ------------------------------------------------------------------
            # Caso 3: Reembolso Médico Aprobado (RMB-{solicitud_id})
            # ------------------------------------------------------------------
            if pref == "RMB":
                rmb = await db.scalar(
                    select(SolicitudReembolso)
                    .options(selectinload(SolicitudReembolso.socio), selectinload(SolicitudReembolso.pago))
                    .where(SolicitudReembolso.id == item_id)
                )
                if not rmb:
                    omitidos += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre="Desconocido",
                            monto_clp=0,
                            estado_recibido=estado_rec,
                            resultado="NO_ENCONTRADO",
                            observacion="Reembolso no encontrado.",
                        )
                    )
                    continue

                socio_nom = rmb.socio.nombre_completo if rmb.socio else "Socio"
                if estado_rec == "PAGADO":
                    if rmb.socio_id == usuario.id:
                        omitidos += 1
                        detalles_out.append(
                            ImportarExcelPagoDetalleOut(
                                id_registro=id_reg,
                                socio_nombre=socio_nom,
                                monto_clp=int(rmb.monto_reembolso or 0),
                                estado_recibido=estado_rec,
                                resultado="OMITIDO_PROBIDAD",
                                observacion="Por probidad administrativa, otro directivo debe liquidar su propio reembolso.",
                            )
                        )
                        continue
                    if rmb.estado != EstadoReembolso.PAGADO:
                        rmb.estado = EstadoReembolso.PAGADO
                        rmb.observacion_pago = obs or "Transferencia bancaria confirmada"
                        pago = rmb.pago
                        if not pago:
                            pago = PagoReembolso(solicitud_id=rmb.id)
                            rmb.pago = pago
                            db.add(pago)
                        pago.metodo_pago = "Transferencia"
                        pago.numero_cheque_o_transferencia = (comprobante or rmb.codigo)[:60]
                        pago.banco_emisor = "BancoEstado"
                        pago.fecha_pago = hoy_str
                        pago.hora_proceso = hora_str
                        pago.pagado_por_id = usuario.id
                        total_pagados += 1
                        monto_pagado += int(rmb.monto_reembolso or 0)
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=socio_nom,
                            monto_clp=int(rmb.monto_reembolso or 0),
                            estado_recibido=estado_rec,
                            resultado="PAGADO",
                            observacion=obs or comprobante or "Pagado",
                        )
                    )
                elif estado_rec == "REBOTADO":
                    motivo_reb = obs or "Transferencia rebotada en banco"
                    rmb.observacion_pago = f"[REBOTADO] {motivo_reb}"
                    total_rebotados += 1
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=socio_nom,
                            monto_clp=int(rmb.monto_reembolso or 0),
                            estado_recibido=estado_rec,
                            resultado="REBOTADO",
                            observacion=motivo_reb,
                        )
                    )
                else:
                    detalles_out.append(
                        ImportarExcelPagoDetalleOut(
                            id_registro=id_reg,
                            socio_nombre=socio_nom,
                            monto_clp=int(rmb.monto_reembolso or 0),
                            estado_recibido=estado_rec,
                            resultado="POR_PAGAR",
                            observacion=obs or "Se mantiene pendiente.",
                        )
                    )

        await db.flush()

        # Recalcular estado global de cada NominaMasiva tocada (PAGADA vs PAGO_PARCIAL)
        nominas_cerradas: List[str] = []
        nominas_parciales: List[str] = []
        for nom_id in sorted(nominas_tocadas_ids):
            nom = await db.scalar(
                select(NominaMasiva)
                .where(NominaMasiva.id == nom_id)
                .options(selectinload(NominaMasiva.detalles))
            )
            if not nom:
                continue
            cod_nom = nom.codigo or f"NOM-{nom.id:04d}"
            hab = [d for d in nom.detalles if d.cumple_antiguedad]
            pagados_nom = [d for d in hab if d.estado_pago == "PAGADO"]
            faltantes_nom = [d for d in hab if d.estado_pago != "PAGADO"]

            if hab and not faltantes_nom:
                nom.estado = "PAGADA"
                nom.fecha_pago_banco = date.today()
                nom.conciliado_por_id = usuario.id
                if ref_gral:
                    nom.comprobante_banco_ref = ref_gral[:100]
                nominas_cerradas.append(cod_nom)
            elif pagados_nom:
                nom.estado = "PAGO_PARCIAL"
                nominas_parciales.append(cod_nom)
            else:
                nom.estado = "PENDIENTE_PAGO"

        restante = await cls.listar_pagos_pendientes(db)

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="IMPORTAR_EXCEL_PAGOS_MASIVOS",
                recurso_tipo="PagosMasivosExcel",
                recurso_id=(filename or "pagos.xlsx")[:60],
                detalles=(
                    f"Excel {filename}: {total_pagados} pagado(s) (${monto_pagado:,.0f} CLP), "
                    f"{total_rebotados} rebotado(s), {restante.total_pendientes} aún pendiente(s) por "
                    f"${restante.monto_total_por_pagar:,.0f} CLP."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()

        return ImportarExcelPagosOut(
            archivo_nombre=filename or "pagos.xlsx",
            total_filas_leidas=leidas_validas,
            total_pagados=total_pagados,
            monto_total_pagado=monto_pagado,
            total_rebotados=total_rebotados,
            total_aun_pendientes=restante.total_pendientes,
            monto_aun_pendiente=restante.monto_total_por_pagar,
            omitidos=omitidos,
            nominas_cerradas=nominas_cerradas,
            nominas_parciales=nominas_parciales,
            detalles=detalles_out,
        )
