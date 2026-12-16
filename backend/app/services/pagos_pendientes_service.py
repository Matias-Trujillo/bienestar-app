"""Servicio de dominio (SRP + OCP) para Bandeja Unificada Por Pagar y Excel (.xlsx) con Validación Select."""
import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, Coroutine, Dict, List, Optional, Tuple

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
    PagoLiquidadoItemOut,
    PagoPendienteItemOut,
    PagosLiquidadosResumenOut,
    PagosPendientesResumenOut,
    RevertirPagoItemOut,
)


def _norm_header(raw: object) -> str:
    txt = str(raw or "").strip().lower()
    for k, v in {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n"}.items():
        txt = txt.replace(k, v)
    return re.sub(r"[^a-z0-9]", "", txt)


def _normalizar_estado_excel(raw: object) -> str:
    txt_norm = re.sub(r"[\s\-]+", "_", str(raw or "").strip().upper())
    if txt_norm in ("PAGADO", "PAGADA", "LIQUIDADO", "LIQUIDADA", "OK", "TRANSFERIDO"):
        return "PAGADO"
    if txt_norm in ("REBOTADO", "REBOTE", "RECHAZADO", "FALLIDO", "DEVUELTO", "OBSERVADO"):
        return "REBOTADO"
    if txt_norm in ("POR_PAGAR", "PENDIENTE", "PENDIENTE_PAGO", "EMITIDO", ""):
        return "POR_PAGAR"
    return txt_norm


@dataclass
class _ResultadoFila:
    detalle: ImportarExcelPagoDetalleOut
    pagados_delta: int = 0
    monto_pagado_delta: int = 0
    rebotados_delta: int = 0
    omitidos_delta: int = 0


class PagosPendientesService:
    """Consolida cuentas Por Pagar (Masivos, Beneficios Individuales y Reembolsos) y gestiona su ciclo .xlsx."""

    ESTADOS_PERMITIDOS_SELECT = ("POR_PAGAR", "PAGADO", "REBOTADO")
    CATEGORIAS_LABEL = {
        "MASIVO": "Nómina Masiva",
        "BENEFICIO": "Beneficio Individual",
        "REEMBOLSO": "Reembolso Médico",
    }

    # ------------------------------------------------------------------
    # Consultas de Bandeja Unificada (SRP por fuente 3FN)
    # ------------------------------------------------------------------

    @classmethod
    async def _listar_masivos(
        cls, db: AsyncSession, nomina_id: Optional[int]
    ) -> List[PagoPendienteItemOut]:
        stmt = (
            select(DetalleNominaMasiva, NominaMasiva)
            .join(NominaMasiva, DetalleNominaMasiva.nomina_id == NominaMasiva.id)
            .where(
                DetalleNominaMasiva.cumple_antiguedad == True,  # noqa: E712
                DetalleNominaMasiva.estado_pago.in_(("PENDIENTE_PAGO", "REBOTADO", "EMITIDO")),
            )
            .order_by(NominaMasiva.id.asc(), DetalleNominaMasiva.nombre_completo.asc())
        )
        if nomina_id is not None:
            stmt = stmt.where(NominaMasiva.id == nomina_id)
        rows = (await db.execute(stmt)).all()

        socio_ids = [d.socio_id for d, _ in rows if d.socio_id]
        user_map: Dict[int, Tuple[str, str, str]] = {}
        if socio_ids:
            u_rows = (
                await db.execute(
                    select(User.id, User.email, User.banco_nombre, User.numero_cuenta_bancaria).where(
                        User.id.in_(socio_ids)
                    )
                )
            ).all()
            user_map = {
                int(uid): (str(em or ""), str(bn or ""), str(nc or ""))
                for uid, em, bn, nc in u_rows
            }

        return [
            PagoPendienteItemOut(
                id_registro=f"MAS-{det.id}",
                origen_tipo="MASIVO",
                categoria_tramite=cls.CATEGORIAS_LABEL["MASIVO"],
                nomina_masiva_id=nom.id,
                codigo_lote=nom.codigo or f"NOM-{nom.id:04d}",
                tipo_solicitud=f"Bono {nom.tipo_bono.capitalize()} ({nom.periodo})",
                socio_id=det.socio_id,
                socio_rut=det.rut,
                socio_nombre=det.nombre_completo,
                socio_email=user_map.get(det.socio_id, ("", "", ""))[0] if det.socio_id else "",
                departamento=det.departamento or "Municipalidad de Peralillo",
                banco_socio=user_map.get(det.socio_id, ("", "", ""))[1] if det.socio_id else "",
                numero_cuenta_socio=user_map.get(det.socio_id, ("", "", ""))[2] if det.socio_id else "",
                monto_clp=int(det.monto or 0),
                estado_pago="REBOTADO" if det.estado_pago == "REBOTADO" else "POR_PAGAR",
                nro_comprobante_banco=det.numero_cheque or "",
                observacion_pago=(getattr(det, "observacion_pago", None) or "").strip(),
                fecha_aprobacion=nom.created_at.strftime("%Y-%m-%d") if nom.created_at else "",
            )
            for det, nom in rows
        ]

    @classmethod
    async def _listar_beneficios(cls, db: AsyncSession) -> List[PagoPendienteItemOut]:
        stmt = (
            select(SolicitudBeneficio)
            .options(selectinload(SolicitudBeneficio.socio))
            .where(
                SolicitudBeneficio.estado == "APROBADO",
                SolicitudBeneficio.nomina_masiva_id.is_(None),
            )
            .order_by(SolicitudBeneficio.id.asc())
        )
        rows = (await db.scalars(stmt)).all()
        salida: List[PagoPendienteItemOut] = []
        for sb in rows:
            obs = (sb.observaciones_admin or "").strip()
            socio = sb.socio
            motivo_corto = (sb.motivo or "").strip()
            detalle = f"{sb.titulo_bono} — {motivo_corto[:55]}" if motivo_corto else sb.titulo_bono
            salida.append(
                PagoPendienteItemOut(
                    id_registro=f"BEN-{sb.id}",
                    origen_tipo="BENEFICIO",
                    categoria_tramite=cls.CATEGORIAS_LABEL["BENEFICIO"],
                    nomina_masiva_id=None,
                    codigo_lote=f"BEN-{sb.id:04d}",
                    tipo_solicitud=detalle,
                    socio_id=sb.socio_id,
                    socio_rut=socio.rut if socio else "",
                    socio_nombre=socio.nombre_completo if socio else "Socio",
                    socio_email=socio.email if socio else "",
                    departamento=(socio.departamento or "") if socio else "",
                    banco_socio=(getattr(socio, "banco_nombre", None) or "") if socio else "",
                    numero_cuenta_socio=(getattr(socio, "numero_cuenta_bancaria", None) or "") if socio else "",
                    monto_clp=int(sb.monto_calculado or 0),
                    estado_pago="REBOTADO" if "[REBOTADO]" in obs.upper() else "POR_PAGAR",
                    nro_comprobante_banco=sb.numero_cheque or "",
                    observacion_pago=obs,
                    fecha_aprobacion=(
                        sb.fecha_revision.strftime("%Y-%m-%d")
                        if sb.fecha_revision
                        else (sb.created_at.strftime("%Y-%m-%d") if sb.created_at else "")
                    ),
                )
            )
        return salida

    @classmethod
    async def _listar_reembolsos(cls, db: AsyncSession) -> List[PagoPendienteItemOut]:
        stmt = (
            select(SolicitudReembolso)
            .options(selectinload(SolicitudReembolso.socio))
            .where(SolicitudReembolso.estado == EstadoReembolso.APROBADO)
            .order_by(SolicitudReembolso.id.asc())
        )
        rows = (await db.scalars(stmt)).all()
        salida: List[PagoPendienteItemOut] = []
        for rmb in rows:
            obs = (getattr(rmb, "observacion_pago", None) or "").strip()
            es_rebote = "[REBOTADO]" in obs.upper() or "rebot" in obs.lower()
            socio = rmb.socio
            prest = (
                rmb.tipo_prestacion.value
                if hasattr(rmb.tipo_prestacion, "value")
                else str(rmb.tipo_prestacion)
            )
            desc = (rmb.descripcion or "").strip()
            detalle = (
                f"Reembolso ({prest}) — {desc[:55]}" if desc else f"Reembolso Médico ({prest})"
            )
            salida.append(
                PagoPendienteItemOut(
                    id_registro=f"RMB-{rmb.id}",
                    origen_tipo="REEMBOLSO",
                    categoria_tramite=cls.CATEGORIAS_LABEL["REEMBOLSO"],
                    nomina_masiva_id=None,
                    codigo_lote=rmb.codigo,
                    tipo_solicitud=detalle,
                    socio_id=rmb.socio_id,
                    socio_rut=socio.rut if socio else "",
                    socio_nombre=socio.nombre_completo if socio else "Socio",
                    socio_email=socio.email if socio else "",
                    departamento=(socio.departamento or "") if socio else "",
                    banco_socio=(getattr(socio, "banco_nombre", None) or "") if socio else "",
                    numero_cuenta_socio=(getattr(socio, "numero_cuenta_bancaria", None) or "") if socio else "",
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
        return salida

    @classmethod
    async def listar_pagos_pendientes(
        cls,
        db: AsyncSession,
        nomina_id: Optional[int] = None,
        tipo: Optional[str] = None,
    ) -> PagosPendientesResumenOut:
        tipo_filtro = (tipo or "").strip().upper()
        items: List[PagoPendienteItemOut] = []

        if not tipo_filtro or tipo_filtro == "MASIVO":
            items.extend(await cls._listar_masivos(db, nomina_id))
        if nomina_id is None and (not tipo_filtro or tipo_filtro == "BENEFICIO"):
            items.extend(await cls._listar_beneficios(db))
        if nomina_id is None and (not tipo_filtro or tipo_filtro == "REEMBOLSO"):
            items.extend(await cls._listar_reembolsos(db))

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

    # ------------------------------------------------------------------
    # Generación Excel .xlsx con Select (DataValidation) y Tipo de Trámite
    # ------------------------------------------------------------------

    @classmethod
    async def generar_excel_xlsx(
        cls,
        db: AsyncSession,
        nomina_id: Optional[int] = None,
        tipo: Optional[str] = None,
    ) -> Tuple[str, bytes]:
        """Genera un Excel .xlsx real con columna Categoria_Tramite y SELECT en Estado_Pago (col J)."""
        resumen = await cls.listar_pagos_pendientes(db, nomina_id=nomina_id, tipo=tipo)

        wb = Workbook()
        ws = wb.active
        ws.title = "Pagos_Por_Pagar"
        ws.freeze_panes = "A2"

        headers = [
            "ID_Registro",
            "Categoria_Tramite",
            "Origen_Lote",
            "Detalle_Tramite",
            "RUN",
            "Nombre_Socio",
            "Correo_Institucional",
            "Departamento",
            "Banco",
            "Numero_Cuenta",
            "Monto_CLP",
            "Estado_Pago",
            "Nro_Comprobante_Banco",
            "Observacion_Rebote",
        ]

        header_fill = PatternFill(start_color="0C2B45", end_color="0C2B45", fill_type="solid")
        editable_header_fill = PatternFill(start_color="006799", end_color="006799", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )

        for col_idx, titulo in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=titulo)
            cell.fill = editable_header_fill if col_idx in (12, 13, 14) else header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border
        ws.row_dimensions[1].height = 26

        row_idx = 2
        for item in resumen.items:
            ws.cell(row=row_idx, column=1, value=item.id_registro)
            ws.cell(row=row_idx, column=2, value=item.categoria_tramite or cls.CATEGORIAS_LABEL.get(item.origen_tipo, item.origen_tipo))
            ws.cell(row=row_idx, column=3, value=item.codigo_lote)
            ws.cell(row=row_idx, column=4, value=item.tipo_solicitud)
            ws.cell(row=row_idx, column=5, value=item.socio_rut)
            ws.cell(row=row_idx, column=6, value=item.socio_nombre)
            ws.cell(row=row_idx, column=7, value=item.socio_email)
            ws.cell(row=row_idx, column=8, value=item.departamento)
            ws.cell(row=row_idx, column=9, value=item.banco_socio)
            ws.cell(row=row_idx, column=10, value=item.numero_cuenta_socio)

            c_monto = ws.cell(row=row_idx, column=11, value=int(item.monto_clp))
            c_monto.number_format = "$#,##0"
            c_monto.alignment = Alignment(horizontal="right", vertical="center")

            c_estado = ws.cell(row=row_idx, column=12, value=item.estado_pago)
            c_estado.alignment = Alignment(horizontal="center", vertical="center")
            c_estado.font = Font(name="Calibri", size=11, bold=True)

            ws.cell(row=row_idx, column=13, value=item.nro_comprobante_banco)
            ws.cell(row=row_idx, column=14, value=item.observacion_pago)

            for c_i in range(1, 15):
                ws.cell(row=row_idx, column=c_i).border = thin_border
            row_idx += 1

        last_data_row = max(2, row_idx - 1)
        if resumen.items:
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
            dv.add(f"L2:L{last_data_row}")

            rango_estado = f"L2:L{last_data_row}"
            ws.conditional_formatting.add(
                rango_estado,
                CellIsRule(
                    operator="equal",
                    formula=['"PAGADO"'],
                    fill=PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"),
                    font=Font(color="166534", bold=True),
                ),
            )
            ws.conditional_formatting.add(
                rango_estado,
                CellIsRule(
                    operator="equal",
                    formula=['"REBOTADO"'],
                    fill=PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
                    font=Font(color="991B1B", bold=True),
                ),
            )
            ws.conditional_formatting.add(
                rango_estado,
                CellIsRule(
                    operator="equal",
                    formula=['"POR_PAGAR"'],
                    fill=PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid"),
                    font=Font(color="92400E", bold=True),
                ),
            )

            total_row = last_data_row + 1
            ws.cell(row=total_row, column=1, value="TOTAL").font = Font(bold=True)
            ws.cell(
                row=total_row,
                column=6,
                value=f"{resumen.total_pendientes} cuenta(s) faltante(s) por pagar",
            ).font = Font(bold=True)
            c_tot = ws.cell(row=total_row, column=11, value=f"=SUM(K2:K{last_data_row})")
            c_tot.font = Font(bold=True, color="0C2B45")
            c_tot.number_format = "$#,##0"
            c_tot.alignment = Alignment(horizontal="right", vertical="center")
            for c_i in range(1, 15):
                cell_t = ws.cell(row=total_row, column=c_i)
                cell_t.fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
                cell_t.border = thin_border

        anchos = {
            1: 13,
            2: 20,
            3: 18,
            4: 38,
            5: 15,
            6: 26,
            7: 28,
            8: 22,
            9: 20,
            10: 22,
            11: 15,
            12: 18,
            13: 24,
            14: 34,
        }
        for col_i, width in anchos.items():
            ws.column_dimensions[get_column_letter(col_i)].width = width

        ws_info = wb.create_sheet(title="Resumen_y_Uso")
        filas_info = [
            ("CONTROL DE PAGOS MASIVOS Y SOLICITUDES POR PAGAR — BIENESTAR PERALILLO", ""),
            ("Fecha de emisión", date.today().isoformat()),
            ("Filtro aplicado", tipo.upper() if tipo else (f"NOMINA #{nomina_id}" if nomina_id else "TODOS")),
            ("Total cuentas faltantes por pagar", resumen.total_pendientes),
            ("Cuentas con rebote previo", resumen.total_rebotados),
            ("Monto total pendiente (CLP)", resumen.monto_total_por_pagar),
            ("Bonos Masivos (Invierno / Navidad)", f"{resumen.total_masivos} ({resumen.monto_masivos:,} CLP)"),
            ("Beneficios Individuales Aprobados", f"{resumen.total_beneficios_ind} ({resumen.monto_beneficios_ind:,} CLP)"),
            ("Reembolsos Médicos Aprobados", f"{resumen.total_reembolsos} ({resumen.monto_reembolsos:,} CLP)"),
            ("", ""),
            ("INSTRUCCIONES DE USO:", ""),
            ("Paso 1", "Revise en 'Pagos_Por_Pagar' la Categoria_Tramite, Detalle_Tramite, Banco y Numero_Cuenta."),
            ("Paso 2", "En la columna L ('Estado_Pago'), seleccione PAGADO o REBOTADO en el desplegable."),
            ("Paso 3", "Opcionalmente indique el comprobante en columna M y motivo de rebote en columna N."),
            ("Paso 4", "Guarde este mismo archivo .xlsx y súbalo en Finanzas -> Por Pagar (Excel Masivo)."),
            ("Paso 5", "Las cuentas REBOTADO o POR_PAGAR seguirán en el sistema para un nuevo Excel."),
        ]
        for r_idx, (k, v) in enumerate(filas_info, 1):
            c1 = ws_info.cell(row=r_idx, column=1, value=k)
            c2 = ws_info.cell(row=r_idx, column=2, value=v)
            if r_idx in (1, 11):
                c1.font = Font(bold=True, size=12, color="0C2B45")
            elif r_idx == 6:
                c1.font = Font(bold=True)
                c2.number_format = "$#,##0"
                c2.font = Font(bold=True, color="166534")
            else:
                c1.font = Font(bold=True)
        ws_info.column_dimensions["A"].width = 38
        ws_info.column_dimensions["B"].width = 68

        out_stream = io.BytesIO()
        wb.save(out_stream)

        partes_nombre = []
        if tipo and tipo.strip():
            partes_nombre.append(tipo.strip().upper())
        if nomina_id:
            partes_nombre.append(f"Lote_{nomina_id}")
        partes_nombre.append(date.today().isoformat())
        filename = f"Nomina_Por_Pagar_Bienestar_{'_'.join(partes_nombre)}.xlsx"
        return filename, out_stream.getvalue()

    # ------------------------------------------------------------------
    # Lectura e Importación Excel / CSV (SRP + Strategy por tipo)
    # ------------------------------------------------------------------

    @classmethod
    def _extraer_filas_archivo(cls, file_bytes: bytes, filename: str) -> List[Dict[str, str]]:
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
                filas_norm.append(
                    {
                        headers[idx]: ("" if idx >= len(row) or row[idx] is None else str(row[idx]).strip())
                        for idx in range(len(headers))
                        if headers[idx]
                    }
                )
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
        return [{_norm_header(k): (v or "").strip() for k, v in row.items() if k} for row in reader]

    @staticmethod
    def _resultado_no_encontrado(id_reg: str, estado_rec: str, msg: str) -> _ResultadoFila:
        return _ResultadoFila(
            detalle=ImportarExcelPagoDetalleOut(
                id_registro=id_reg,
                socio_nombre="Desconocido",
                monto_clp=0,
                estado_recibido=estado_rec,
                resultado="NO_ENCONTRADO",
                observacion=msg,
            ),
            omitidos_delta=1,
        )

    @staticmethod
    def _resultado_probidad(
        id_reg: str, socio_nom: str, monto: int, estado_rec: str, recurso: str
    ) -> _ResultadoFila:
        return _ResultadoFila(
            detalle=ImportarExcelPagoDetalleOut(
                id_registro=id_reg,
                socio_nombre=socio_nom,
                monto_clp=monto,
                estado_recibido=estado_rec,
                resultado="OMITIDO_PROBIDAD",
                observacion=f"Por probidad administrativa, otro directivo debe liquidar su propia {recurso}.",
            ),
            omitidos_delta=1,
        )

    @classmethod
    async def _procesar_masivo(
        cls,
        db: AsyncSession,
        id_reg: str,
        item_id: int,
        estado_rec: str,
        comprobante: str,
        obs: str,
        usuario: User,
        ahora: datetime,
        hoy_str: str,
        hora_str: str,
        nominas_tocadas_ids: set[int],
    ) -> _ResultadoFila:
        det = await db.get(DetalleNominaMasiva, item_id)
        if not det:
            return cls._resultado_no_encontrado(
                id_reg, estado_rec, "Registro masivo no encontrado en base de datos."
            )

        nominas_tocadas_ids.add(det.nomina_id)
        sb = await db.scalar(
            select(SolicitudBeneficio).where(
                SolicitudBeneficio.nomina_masiva_id == det.nomina_id,
                SolicitudBeneficio.socio_id == det.socio_id,
            )
        )
        monto = int(det.monto or 0)

        if estado_rec == "PAGADO":
            if det.estado_pago != "PAGADO":
                socio_det = await db.get(User, det.socio_id) if det.socio_id else None
                banco_final = (
                    (getattr(socio_det, "banco_nombre", None) if socio_det else None)
                    or det.banco
                    or "Banco"
                )[:80]
                comp_final = (comprobante or det.numero_cheque or f"TRF-MAS-{det.id:04d}")[:60]
                det.estado_pago = "PAGADO"
                det.observacion_pago = obs or "Transferencia bancaria confirmada"
                det.banco = banco_final[:100]
                det.numero_cheque = comp_final
                if sb:
                    sb.estado = "LIQUIDADO"
                    sb.fecha_liquidacion = ahora
                    sb.liquidado_por_id = usuario.id
                    sb.metodo_pago = sb.metodo_pago or "Transferencia"
                    sb.banco_emisor = sb.banco_emisor or banco_final
                    sb.numero_cheque = comp_final
                pag_d, m_d, om_d = 1, monto, 0
            else:
                pag_d, m_d, om_d = 0, 0, 1
            return _ResultadoFila(
                detalle=ImportarExcelPagoDetalleOut(
                    id_registro=id_reg,
                    socio_nombre=det.nombre_completo,
                    monto_clp=monto,
                    estado_recibido=estado_rec,
                    resultado="PAGADO",
                    observacion=obs or det.numero_cheque or "Pago masivo confirmado",
                ),
                pagados_delta=pag_d,
                monto_pagado_delta=m_d,
                omitidos_delta=om_d,
            )

        if estado_rec == "REBOTADO":
            det.estado_pago = "REBOTADO"
            det.observacion_pago = obs or "Transferencia rebotada / cuenta con observación bancaria"
            if sb and sb.estado != "LIQUIDADO":
                sb.estado = "APROBADO"
                sb.observaciones_admin = f"[REBOTADO] {det.observacion_pago}"
            return _ResultadoFila(
                detalle=ImportarExcelPagoDetalleOut(
                    id_registro=id_reg,
                    socio_nombre=det.nombre_completo,
                    monto_clp=monto,
                    estado_recibido=estado_rec,
                    resultado="REBOTADO",
                    observacion=det.observacion_pago,
                ),
                rebotados_delta=1,
            )

        det.estado_pago = "PENDIENTE_PAGO"
        if obs:
            det.observacion_pago = obs
        return _ResultadoFila(
            detalle=ImportarExcelPagoDetalleOut(
                id_registro=id_reg,
                socio_nombre=det.nombre_completo,
                monto_clp=monto,
                estado_recibido=estado_rec,
                resultado="POR_PAGAR",
                observacion=obs or "Se mantiene pendiente para el próximo lote.",
            )
        )

    @classmethod
    async def _procesar_beneficio(
        cls,
        db: AsyncSession,
        id_reg: str,
        item_id: int,
        estado_rec: str,
        comprobante: str,
        obs: str,
        usuario: User,
        ahora: datetime,
        hoy_str: str,
        hora_str: str,
        nominas_tocadas_ids: set[int],
    ) -> _ResultadoFila:
        sb = await db.scalar(
            select(SolicitudBeneficio)
            .options(selectinload(SolicitudBeneficio.socio))
            .where(SolicitudBeneficio.id == item_id)
        )
        if not sb:
            return cls._resultado_no_encontrado(id_reg, estado_rec, "Beneficio no encontrado.")

        socio_nom = sb.socio.nombre_completo if sb.socio else "Socio"
        monto = int(sb.monto_calculado or 0)

        if estado_rec == "PAGADO":
            if sb.socio_id == usuario.id:
                return cls._resultado_probidad(id_reg, socio_nom, monto, estado_rec, "solicitud de beneficio")
            if sb.estado != "LIQUIDADO":
                sb.estado = "LIQUIDADO"
                sb.fecha_liquidacion = ahora
                sb.liquidado_por_id = usuario.id
                sb.metodo_pago = sb.metodo_pago or "Transferencia"
                sb.banco_emisor = sb.banco_emisor or (getattr(sb.socio, "banco_nombre", None) or "Banco")
                sb.numero_cheque = (comprobante or f"TRF-BEN-{sb.id:04d}")[:60]
                if obs:
                    sb.observaciones_admin = obs
                pag_d, m_d, om_d = 1, monto, 0
            else:
                pag_d, m_d, om_d = 0, 0, 1
            return _ResultadoFila(
                detalle=ImportarExcelPagoDetalleOut(
                    id_registro=id_reg,
                    socio_nombre=socio_nom,
                    monto_clp=monto,
                    estado_recibido=estado_rec,
                    resultado="PAGADO",
                    observacion=obs or sb.numero_cheque or "Beneficio liquidado",
                ),
                pagados_delta=pag_d,
                monto_pagado_delta=m_d,
                omitidos_delta=om_d,
            )

        if estado_rec == "REBOTADO":
            motivo_reb = obs or "Transferencia rebotada en banco"
            sb.observaciones_admin = f"[REBOTADO] {motivo_reb}"
            return _ResultadoFila(
                detalle=ImportarExcelPagoDetalleOut(
                    id_registro=id_reg,
                    socio_nombre=socio_nom,
                    monto_clp=monto,
                    estado_recibido=estado_rec,
                    resultado="REBOTADO",
                    observacion=motivo_reb,
                ),
                rebotados_delta=1,
            )

        return _ResultadoFila(
            detalle=ImportarExcelPagoDetalleOut(
                id_registro=id_reg,
                socio_nombre=socio_nom,
                monto_clp=monto,
                estado_recibido=estado_rec,
                resultado="POR_PAGAR",
                observacion=obs or "Se mantiene pendiente.",
            )
        )

    @classmethod
    async def _procesar_reembolso(
        cls,
        db: AsyncSession,
        id_reg: str,
        item_id: int,
        estado_rec: str,
        comprobante: str,
        obs: str,
        usuario: User,
        ahora: datetime,
        hoy_str: str,
        hora_str: str,
        nominas_tocadas_ids: set[int],
    ) -> _ResultadoFila:
        rmb = await db.scalar(
            select(SolicitudReembolso)
            .options(selectinload(SolicitudReembolso.socio), selectinload(SolicitudReembolso.pago))
            .where(SolicitudReembolso.id == item_id)
        )
        if not rmb:
            return cls._resultado_no_encontrado(id_reg, estado_rec, "Reembolso no encontrado.")

        socio_nom = rmb.socio.nombre_completo if rmb.socio else "Socio"
        monto = int(rmb.monto_reembolso or 0)

        if estado_rec == "PAGADO":
            if rmb.socio_id == usuario.id:
                return cls._resultado_probidad(id_reg, socio_nom, monto, estado_rec, "solicitud de reembolso")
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
                pago.banco_emisor = (getattr(rmb.socio, "banco_nombre", None) or "Banco")
                pago.fecha_pago = hoy_str
                pago.hora_proceso = hora_str
                pago.pagado_por_id = usuario.id
                # Transferencia bancaria liquidada por Excel: marca recepción conforme automática
                pago.recepcion_conforme = True
                pago.recepcion_conforme_at = ahora
                pag_d, m_d, om_d = 1, monto, 0
            else:
                pag_d, m_d, om_d = 0, 0, 1
            return _ResultadoFila(
                detalle=ImportarExcelPagoDetalleOut(
                    id_registro=id_reg,
                    socio_nombre=socio_nom,
                    monto_clp=monto,
                    estado_recibido=estado_rec,
                    resultado="PAGADO",
                    observacion=obs or comprobante or "Reembolso pagado",
                ),
                pagados_delta=pag_d,
                monto_pagado_delta=m_d,
                omitidos_delta=om_d,
            )

        if estado_rec == "REBOTADO":
            motivo_reb = obs or "Transferencia rebotada en banco"
            rmb.observacion_pago = f"[REBOTADO] {motivo_reb}"
            return _ResultadoFila(
                detalle=ImportarExcelPagoDetalleOut(
                    id_registro=id_reg,
                    socio_nombre=socio_nom,
                    monto_clp=monto,
                    estado_recibido=estado_rec,
                    resultado="REBOTADO",
                    observacion=motivo_reb,
                ),
                rebotados_delta=1,
            )

        return _ResultadoFila(
            detalle=ImportarExcelPagoDetalleOut(
                id_registro=id_reg,
                socio_nombre=socio_nom,
                monto_clp=monto,
                estado_recibido=estado_rec,
                resultado="POR_PAGAR",
                observacion=obs or "Se mantiene pendiente.",
            )
        )

    @classmethod
    async def _sincronizar_nominas_masivas(
        cls,
        db: AsyncSession,
        nominas_tocadas_ids: set[int],
        usuario: User,
        ref_gral: str,
    ) -> Tuple[List[str], List[str]]:
        cerradas: List[str] = []
        parciales: List[str] = []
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
                cerradas.append(cod_nom)
            elif pagados_nom:
                nom.estado = "PAGO_PARCIAL"
                nom.fecha_pago_banco = None
                nom.comprobante_banco_ref = None
                parciales.append(cod_nom)
            else:
                nom.estado = "PENDIENTE_PAGO"
                nom.fecha_pago_banco = None
                nom.comprobante_banco_ref = None
        return cerradas, parciales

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

        HandlerFn = Callable[..., Coroutine[object, object, _ResultadoFila]]
        estrategias: Dict[str, HandlerFn] = {
            "MAS": cls._procesar_masivo,
            "BEN": cls._procesar_beneficio,
            "RMB": cls._procesar_reembolso,
        }

        detalles_out: List[ImportarExcelPagoDetalleOut] = []
        nominas_tocadas_ids: set[int] = set()
        total_pagados = monto_pagado = total_rebotados = omitidos = leidas_validas = 0

        for fila in filas:
            id_reg = (
                fila.get("idregistro") or fila.get("id") or fila.get("registro") or ""
            ).strip().upper()
            if not id_reg or id_reg == "TOTAL" or not re.match(r"^(MAS|BEN|RMB)-\d+$", id_reg):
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
            res_fila = await estrategias[pref](
                db,
                id_reg,
                int(num_str),
                estado_rec,
                comprobante,
                obs,
                usuario,
                ahora,
                hoy_str,
                hora_str,
                nominas_tocadas_ids,
            )
            detalles_out.append(res_fila.detalle)
            total_pagados += res_fila.pagados_delta
            monto_pagado += res_fila.monto_pagado_delta
            total_rebotados += res_fila.rebotados_delta
            omitidos += res_fila.omitidos_delta

        await db.flush()
        nominas_cerradas, nominas_parciales = await cls._sincronizar_nominas_masivas(
            db, nominas_tocadas_ids, usuario, ref_gral
        )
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

    @classmethod
    async def listar_pagos_liquidados(
        cls,
        db: AsyncSession,
        nomina_id: Optional[int] = None,
        tipo: Optional[str] = None,
        limit: int = 120,
    ) -> PagosLiquidadosResumenOut:
        """Lista pagos ya marcados como PAGADO/LIQUIDADO para auditoría o reversión por error humano."""
        tipo_f = (tipo or "").strip().upper()
        if nomina_id is not None and not tipo_f:
            tipo_f = "MASIVO"

        items: List[PagoLiquidadoItemOut] = []

        if tipo_f in ("", "TODOS", "MASIVO"):
            stmt_mas = (
                select(DetalleNominaMasiva, NominaMasiva, User)
                .join(NominaMasiva, DetalleNominaMasiva.nomina_id == NominaMasiva.id)
                .outerjoin(User, DetalleNominaMasiva.socio_id == User.id)
                .where(
                    DetalleNominaMasiva.cumple_antiguedad == True,  # noqa: E712
                    DetalleNominaMasiva.monto > 0,
                    DetalleNominaMasiva.estado_pago == "PAGADO",
                )
                .order_by(DetalleNominaMasiva.nomina_id.desc(), DetalleNominaMasiva.id.desc())
            )
            if nomina_id is not None:
                stmt_mas = stmt_mas.where(NominaMasiva.id == nomina_id)
            for det, nom, socio in (await db.execute(stmt_mas)).all():
                fecha_p = (
                    det.updated_at.strftime("%d-%m-%Y %H:%M")
                    if getattr(det, "updated_at", None)
                    else (nom.fecha_pago_banco.isoformat() if nom.fecha_pago_banco else "")
                )
                items.append(
                    PagoLiquidadoItemOut(
                        id_registro=f"MAS-{det.id}",
                        origen_tipo="MASIVO",
                        categoria_tramite=cls.CATEGORIAS_LABEL["MASIVO"],
                        nomina_masiva_id=nom.id,
                        codigo_lote=nom.codigo or f"NOM-{nom.id:04d}",
                        tipo_solicitud=nom.titulo,
                        socio_id=det.socio_id,
                        socio_rut=det.rut,
                        socio_nombre=det.nombre_completo,
                        departamento=det.departamento or "",
                        banco_socio=(getattr(socio, "banco_nombre", None) or det.banco or ""),
                        numero_cuenta_socio=(getattr(socio, "numero_cuenta_bancaria", None) or ""),
                        monto_clp=int(det.monto or 0),
                        estado_lote=nom.estado or "",
                        nro_comprobante_banco=det.numero_cheque or "",
                        fecha_pago=fecha_p,
                    )
                )

        if tipo_f in ("", "TODOS", "BENEFICIO"):
            stmt_ben = (
                select(SolicitudBeneficio, User)
                .join(User, SolicitudBeneficio.socio_id == User.id)
                .where(
                    SolicitudBeneficio.nomina_masiva_id.is_(None),
                    SolicitudBeneficio.estado == "LIQUIDADO",
                )
                .order_by(SolicitudBeneficio.fecha_liquidacion.desc(), SolicitudBeneficio.id.desc())
            )
            for sb, socio in (await db.execute(stmt_ben)).all():
                items.append(
                    PagoLiquidadoItemOut(
                        id_registro=f"BEN-{sb.id}",
                        origen_tipo="BENEFICIO",
                        categoria_tramite=cls.CATEGORIAS_LABEL["BENEFICIO"],
                        nomina_masiva_id=None,
                        codigo_lote=f"BEN-{sb.id:04d}",
                        tipo_solicitud=sb.titulo_bono,
                        socio_id=socio.id,
                        socio_rut=socio.rut,
                        socio_nombre=socio.nombre_completo,
                        departamento=socio.departamento or "",
                        banco_socio=(getattr(socio, "banco_nombre", None) or sb.banco_emisor or ""),
                        numero_cuenta_socio=(getattr(socio, "numero_cuenta_bancaria", None) or ""),
                        monto_clp=int(sb.monto_calculado or 0),
                        estado_lote="LIQUIDADO",
                        nro_comprobante_banco=sb.numero_cheque or "",
                        fecha_pago=sb.fecha_liquidacion.strftime("%d-%m-%Y %H:%M")
                        if sb.fecha_liquidacion
                        else "",
                    )
                )

        if tipo_f in ("", "TODOS", "REEMBOLSO"):
            stmt_rmb = (
                select(SolicitudReembolso, User, PagoReembolso)
                .join(User, SolicitudReembolso.socio_id == User.id)
                .outerjoin(PagoReembolso, PagoReembolso.solicitud_id == SolicitudReembolso.id)
                .where(SolicitudReembolso.estado == EstadoReembolso.PAGADO)
                .order_by(SolicitudReembolso.id.desc())
            )
            for rmb, socio, pago in (await db.execute(stmt_rmb)).all():
                items.append(
                    PagoLiquidadoItemOut(
                        id_registro=f"RMB-{rmb.id}",
                        origen_tipo="REEMBOLSO",
                        categoria_tramite=cls.CATEGORIAS_LABEL["REEMBOLSO"],
                        nomina_masiva_id=None,
                        codigo_lote=rmb.codigo,
                        tipo_solicitud=f"Reembolso ({rmb.tipo_prestacion.value if hasattr(rmb.tipo_prestacion, 'value') else rmb.tipo_prestacion})",
                        socio_id=socio.id,
                        socio_rut=socio.rut,
                        socio_nombre=socio.nombre_completo,
                        departamento=socio.departamento or "",
                        banco_socio=(getattr(socio, "banco_nombre", None) or (pago.banco_emisor if pago else "") or ""),
                        numero_cuenta_socio=(getattr(socio, "numero_cuenta_bancaria", None) or ""),
                        monto_clp=int(rmb.monto_reembolso or 0),
                        estado_lote="PAGADO",
                        nro_comprobante_banco=(pago.numero_cheque_o_transferencia if pago else "") or "",
                        fecha_pago=(pago.fecha_pago if pago else "") or "",
                    )
                )

        items_acotados = items[: max(1, min(limit, 500))]
        return PagosLiquidadosResumenOut(
            total_liquidados=len(items),
            monto_total_liquidado=sum(it.monto_clp for it in items),
            items=items_acotados,
        )

    @classmethod
    async def revertir_pago_item(
        cls,
        db: AsyncSession,
        id_registro: str,
        motivo: str,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> RevertirPagoItemOut:
        """Revierte un pago individual marcado como PAGADO por error y lo devuelve a POR_PAGAR."""
        id_norm = (id_registro or "").strip().upper()
        if not re.match(r"^(MAS|BEN|RMB)-\d+$", id_norm):
            raise HTTPException(status_code=400, detail="Identificador de registro inválido (use MAS-, BEN- o RMB-).")
        motivo_limpio = (motivo or "").strip()
        if len(motivo_limpio) < 5:
            raise HTTPException(
                status_code=400,
                detail="Debe ingresar un motivo claro de al menos 5 caracteres para revertir el pago.",
            )

        pref, num_str = id_norm.split("-", 1)
        item_id = int(num_str)
        socio_nombre = ""
        monto_clp = 0
        nomina_codigo: Optional[str] = None
        nomina_estado_nuevo: Optional[str] = None

        if pref == "MAS":
            det = await db.get(DetalleNominaMasiva, item_id)
            if not det:
                raise HTTPException(status_code=404, detail="Registro de nómina masiva no encontrado.")
            if (det.estado_pago or "").upper() != "PAGADO":
                raise HTTPException(
                    status_code=400,
                    detail=f"El registro {id_norm} no está en estado PAGADO (estado actual: {det.estado_pago}).",
                )
            socio_nombre = det.nombre_completo
            monto_clp = int(det.monto or 0)
            det.estado_pago = "PENDIENTE_PAGO"
            det.observacion_pago = f"[REVERTIDO] {motivo_limpio}"

            sb = await db.scalar(
                select(SolicitudBeneficio).where(
                    SolicitudBeneficio.nomina_masiva_id == det.nomina_id,
                    SolicitudBeneficio.socio_id == det.socio_id,
                )
            )
            if sb:
                sb.estado = "APROBADO"
                sb.fecha_liquidacion = None
                sb.liquidado_por_id = None
                sb.observaciones_admin = f"[PAGO REVERTIDO] {motivo_limpio}"

            await db.flush()
            await cls._sincronizar_nominas_masivas(db, {det.nomina_id}, usuario, "")
            nom = await db.get(NominaMasiva, det.nomina_id)
            if nom:
                nomina_codigo = nom.codigo or f"NOM-{nom.id:04d}"
                nomina_estado_nuevo = nom.estado

        elif pref == "BEN":
            sb = await db.scalar(
                select(SolicitudBeneficio)
                .options(selectinload(SolicitudBeneficio.socio))
                .where(SolicitudBeneficio.id == item_id)
            )
            if not sb:
                raise HTTPException(status_code=404, detail="Beneficio individual no encontrado.")
            if sb.estado != "LIQUIDADO":
                raise HTTPException(
                    status_code=400,
                    detail=f"El beneficio {id_norm} no está en estado LIQUIDADO (actual: {sb.estado}).",
                )
            socio_nombre = sb.socio.nombre_completo if sb.socio else "Socio"
            monto_clp = int(sb.monto_calculado or 0)
            sb.estado = "APROBADO"
            sb.fecha_liquidacion = None
            sb.liquidado_por_id = None
            sb.numero_cheque = None
            sb.observaciones_admin = f"[PAGO REVERTIDO] {motivo_limpio}"

        else:  # RMB
            rmb = await db.scalar(
                select(SolicitudReembolso)
                .options(selectinload(SolicitudReembolso.socio), selectinload(SolicitudReembolso.pago))
                .where(SolicitudReembolso.id == item_id)
            )
            if not rmb:
                raise HTTPException(status_code=404, detail="Reembolso médico no encontrado.")
            if rmb.estado != EstadoReembolso.PAGADO:
                raise HTTPException(
                    status_code=400,
                    detail=f"El reembolso {id_norm} no está en estado PAGADO.",
                )
            socio_nombre = rmb.socio.nombre_completo if rmb.socio else "Socio"
            monto_clp = int(rmb.monto_reembolso or 0)
            rmb.estado = EstadoReembolso.APROBADO
            rmb.observacion_pago = f"[REVERTIDO] {motivo_limpio}"
            if rmb.pago:
                await db.delete(rmb.pago)

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="REVERTIR_PAGO_ERRONEO",
                recurso_tipo="PagoPendienteItem",
                recurso_id=id_norm,
                detalles=(
                    f"Pago revertido a POR_PAGAR para {socio_nombre} ({id_norm}, ${monto_clp:,.0f} CLP). "
                    f"Motivo: {motivo_limpio}."
                    + (f" Lote {nomina_codigo} actualizado a {nomina_estado_nuevo}." if nomina_codigo else "")
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()

        return RevertirPagoItemOut(
            id_registro=id_norm,
            socio_nombre=socio_nombre,
            monto_clp=monto_clp,
            estado_nuevo="POR_PAGAR",
            nomina_codigo=nomina_codigo,
            nomina_estado_nuevo=nomina_estado_nuevo,
            mensaje=(
                f"Pago de {socio_nombre} ({id_norm}) revertido a POR_PAGAR. "
                + (
                    f"La nómina {nomina_codigo} quedó en estado {nomina_estado_nuevo}."
                    if nomina_codigo
                    else "Vuelve a estar disponible para descargar en Excel."
                )
            ),
        )
