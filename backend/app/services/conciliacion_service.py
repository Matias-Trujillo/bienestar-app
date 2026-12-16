"""Servicio de dominio para HU-07: Conciliación Cód. 47 RRHH y Cartola BancoEstado."""
from datetime import date, datetime, timezone
import re
from typing import Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models import (
    AuditLog,
    ConciliacionPlanilla,
    DetalleNominaMasiva,
    NominaMasiva,
    PagoAporteMensual,
    PagoReembolso,
    SolicitudBeneficio,
    SolicitudReembolso,
    User,
    UserRole,
)
from app.schemas.finanzas import (
    ActualizarSueldoDesdeAporteIn,
    BorradorConciliacionIn,
    CartolaBancoEstadoIn,
    CartolaConciliacionResultOut,
    ChequeConciliadoOut,
    ChequeEnTransitoOut,
    ConciliacionPlanillaDetalleOut,
    ConciliacionPlanillaIn,
    ConciliacionPlanillaOut,
    ConfirmarBorradorIn,
    HistorialAporteSocioItemOut,
    HistorialAporteSocioOut,
    NominaMasivaConciliadaOut,
    NominaMasivaPendienteOut,
    PagoAporteMensualOut,
    RegularizarAporteIn,
)


def _normalizar_rut(rut: str) -> str:
    return re.sub(r"[^0-9kK]", "", (rut or "")).upper()


def _calcular_cuota_4pct(sueldo_base_clp: Optional[int]) -> int:
    base = int(sueldo_base_clp or 750000)
    pct = settings.AFILIACION_PORCENTAJE_DESCUENTO / 100.0
    return int(round(base * pct))


def _estimar_sueldo_desde_cuota(cuota_clp: int) -> int:
    pct = settings.AFILIACION_PORCENTAJE_DESCUENTO / 100.0
    if pct <= 0 or cuota_clp <= 0:
        return 750000
    return int(round(cuota_clp / pct))


def _formatear_antiguedad(meses: int) -> str:
    total = max(0, int(meses))
    anios = total // 12
    resto = total % 12
    if anios == 0:
        return f"{resto} {'Mes' if resto == 1 else 'Meses'}"
    if resto == 0:
        return f"{anios} {'Año' if anios == 1 else 'Años'}"
    return f"{anios} {'Año' if anios == 1 else 'Años'}, {resto} {'Mes' if resto == 1 else 'Meses'}"


def _normalizar_numero_cheque(valor: str) -> str:
    limpio = re.sub(r"[^0-9]", "", (valor or ""))
    return limpio.lstrip("0") or limpio


def _extraer_cheque_de_texto(texto: str) -> str:
    # Busca patrones como "CHQ 0045123", "CHEQUE N° 45123", "CH-45123" o secuencias de 4+ dígitos
    m = re.search(r"(?:cheque|chq|ch|doc|nro|n°)\D{0,6}(\d{3,12})", texto or "", re.IGNORECASE)
    if m:
        return _normalizar_numero_cheque(m.group(1))
    m2 = re.search(r"\b(\d{4,12})\b", texto or "")
    return _normalizar_numero_cheque(m2.group(1)) if m2 else ""


def _conciliacion_to_out(c: ConciliacionPlanilla) -> ConciliacionPlanillaOut:
    return ConciliacionPlanillaOut(
        id=c.id,
        codigo=c.codigo,
        periodo=c.periodo,
        archivo_rrhh_nombre=c.archivo_rrhh_nombre,
        monto_declarado_rrhh=c.monto_declarado_rrhh,
        monto_cartola_banco=c.monto_cartola_banco,
        diferencia_clp=c.diferencia_clp,
        comprobante_banco_ref=c.comprobante_banco_ref,
        total_socios_evaluados=c.total_socios_evaluados,
        socios_al_dia=c.socios_al_dia,
        socios_con_brecha=c.socios_con_brecha,
        estado=c.estado,
        observaciones=c.observaciones or "",
        registrado_por_nombre=c.registrado_por_nombre,
        created_at=c.created_at,
    )


def _detalle_to_out(d: PagoAporteMensual) -> PagoAporteMensualOut:
    return PagoAporteMensualOut(
        id=d.id,
        conciliacion_id=d.conciliacion_id,
        socio_id=d.socio_id,
        socio_rut=d.socio_rut,
        socio_nombre=d.socio_nombre,
        periodo=d.periodo,
        monto_esperado=d.monto_esperado,
        monto_descontado_cod47=d.monto_descontado_cod47,
        diferencia=d.diferencia,
        sueldo_base_registrado=int(getattr(d, "sueldo_base_registrado", 750000) or 750000),
        sueldo_base_estimado_rrhh=getattr(d, "sueldo_base_estimado_rrhh", None),
        cambio_detectado=bool(getattr(d, "cambio_detectado", False)),
        antiguedad_aplicada=bool(getattr(d, "antiguedad_aplicada", False)),
        estado=d.estado,
        motivo_brecha=d.motivo_brecha or "",
        regularizado_por_nombre=d.regularizado_por_nombre,
        regularizado_at=d.regularizado_at,
    )


class ConciliacionService:
    """Gestiona la conciliación de aportes 4% (Cód. 47), sincronización con socios y cruce BancoEstado."""

    DIAS_ALERTA_CHEQUE = 60
    ESTADOS_ACREDITAN_MES = ("AL_DIA", "VARIACION_SUELDO", "REGULARIZADO")

    @classmethod
    async def _sincronizar_perfil_socio_post_aporte(
        cls, db: AsyncSession, socio: User, detalle: PagoAporteMensual
    ) -> None:
        """Impacta la cuota 4% confirmada en `User.meses_antiguedad`, `antiguedad` y `estado_previsional`.

        Es estrictamente idempotente por (socio_id, periodo): un mismo YYYY-MM jamás suma dos veces.
        """
        if detalle.estado in cls.ESTADOS_ACREDITAN_MES and not detalle.antiguedad_aplicada:
            ya_acreditado_periodo = await db.scalar(
                select(PagoAporteMensual.id)
                .join(ConciliacionPlanilla, PagoAporteMensual.conciliacion_id == ConciliacionPlanilla.id)
                .where(
                    PagoAporteMensual.socio_id == socio.id,
                    PagoAporteMensual.periodo == detalle.periodo,
                    PagoAporteMensual.antiguedad_aplicada == True,  # noqa: E712
                    PagoAporteMensual.id != detalle.id,
                    ConciliacionPlanilla.estado != "EN_REVISION",
                )
            )
            if not ya_acreditado_periodo:
                nuevos_meses = int(socio.meses_antiguedad or 0) + 1
                socio.meses_antiguedad = nuevos_meses
                socio.antiguedad = _formatear_antiguedad(nuevos_meses)
                detalle.antiguedad_aplicada = True

        # Evaluar si al socio le queda alguna brecha abierta en conciliaciones confirmadas
        await db.flush()
        brechas_abiertas = (
            await db.scalar(
                select(func.count(PagoAporteMensual.id))
                .join(ConciliacionPlanilla, PagoAporteMensual.conciliacion_id == ConciliacionPlanilla.id)
                .where(
                    PagoAporteMensual.socio_id == socio.id,
                    PagoAporteMensual.estado == "BRECHA",
                    ConciliacionPlanilla.estado != "EN_REVISION",
                )
            )
            or 0
        )
        socio.estado_previsional = "Con brecha" if brechas_abiertas > 0 else "Al día"
        db.add(socio)

    @classmethod
    def _clasificar_descuento_cod47(
        cls,
        esperado: int,
        descontado: int,
        observacion_usuario: str = "",
    ) -> tuple[str, Optional[int], bool, str]:
        """Clasifica una fila Cód. 47 detectando brechas o posibles aumentos de sueldo no actualizados."""
        obs_limpia = (observacion_usuario or "").strip()
        if obs_limpia.lower().startswith("descuento normal c"):
            obs_limpia = ""

        if descontado <= 0 or descontado < esperado:
            motivo = (
                obs_limpia
                or "Descuento inferior al 4% esperado o en cero (posible licencia médica o permiso sin goce)."
            )
            return "BRECHA", None, True, motivo
        if esperado > 0 and descontado > esperado:
            sueldo_est = _estimar_sueldo_desde_cuota(descontado)
            motivo = (
                obs_limpia
                or (
                    f"Posible aumento salarial detectado: RRHH descontó ${descontado:,.0f} vs "
                    f"${esperado:,.0f} esperado (sueldo base estimado: ${sueldo_est:,.0f})."
                )
            )
            return "VARIACION_SUELDO", sueldo_est, True, motivo
        return "AL_DIA", None, False, (observacion_usuario or "").strip()

    @classmethod
    async def generar_borrador_mensual(
        cls,
        db: AsyncSession,
        payload: BorradorConciliacionIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> ConciliacionPlanillaDetalleOut:
        """Genera (o regenera) una propuesta mensual 4% en estado EN_REVISION sin impactar aún socios ni caja."""
        ya_confirmada = await db.scalar(
            select(ConciliacionPlanilla).where(
                ConciliacionPlanilla.periodo == payload.periodo,
                ConciliacionPlanilla.estado != "EN_REVISION",
            )
        )
        if ya_confirmada:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"El período {payload.periodo} ya cuenta con la conciliación confirmada "
                    f"{ya_confirmada.codigo}. No se permiten conciliaciones duplicadas para un mismo mes."
                ),
            )

        borrador_previo = await db.scalar(
            select(ConciliacionPlanilla).where(
                ConciliacionPlanilla.periodo == payload.periodo,
                ConciliacionPlanilla.estado == "EN_REVISION",
            )
        )
        if borrador_previo:
            await db.delete(borrador_previo)
            await db.flush()

        socios_activos = (
            await db.scalars(
                select(User)
                .where(
                    User.rol == UserRole.SOCIO,
                    User.is_active == True,  # noqa: E712
                )
                .order_by(User.nombre_completo.asc())
            )
        ).all()

        if not socios_activos:
            raise HTTPException(
                status_code=400,
                detail="No existen socios activos registrados para generar el borrador mensual del 4%.",
            )

        correlativo = (
            await db.scalar(
                select(func.count(ConciliacionPlanilla.id)).where(
                    ConciliacionPlanilla.periodo == payload.periodo
                )
            )
            or 0
        ) + 1
        periodo_compact = payload.periodo.replace("-", "")
        codigo = f"REV-{periodo_compact}-{correlativo:03d}"
        while await db.scalar(select(ConciliacionPlanilla.id).where(ConciliacionPlanilla.codigo == codigo)):
            correlativo += 1
            codigo = f"REV-{periodo_compact}-{correlativo:03d}"

        total_esperado = 0
        conciliacion = ConciliacionPlanilla(
            codigo=codigo,
            periodo=payload.periodo,
            archivo_rrhh_nombre=f"Borrador_Cod47_{payload.periodo}.csv",
            monto_declarado_rrhh=0,
            monto_cartola_banco=0,
            diferencia_clp=0,
            comprobante_banco_ref="PENDIENTE_VALIDACION",
            estado="EN_REVISION",
            observaciones=(payload.observaciones or "").strip() or "Propuesta mensual generada para revisión contra planilla RRHH.",
            registrado_por_id=usuario.id,
            registrado_por_nombre=usuario.nombre_completo,
        )
        db.add(conciliacion)
        await db.flush()

        detalles_creados: List[PagoAporteMensual] = []
        for socio in socios_activos:
            sueldo_base = int(getattr(socio, "sueldo_base_clp", None) or 750000)
            esperado = _calcular_cuota_4pct(sueldo_base)
            total_esperado += esperado
            det = PagoAporteMensual(
                conciliacion_id=conciliacion.id,
                socio_id=socio.id,
                socio_rut=socio.rut,
                socio_nombre=socio.nombre_completo,
                periodo=payload.periodo,
                sueldo_base_registrado=sueldo_base,
                sueldo_base_estimado_rrhh=None,
                monto_esperado=esperado,
                monto_descontado_cod47=esperado,
                diferencia=0,
                cambio_detectado=False,
                antiguedad_aplicada=False,
                estado="PENDIENTE_REVISION",
                motivo_brecha="",
            )
            db.add(det)
            detalles_creados.append(det)

        conciliacion.monto_declarado_rrhh = total_esperado
        conciliacion.total_socios_evaluados = len(detalles_creados)
        conciliacion.socios_al_dia = 0
        conciliacion.socios_con_brecha = 0

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="GENERAR_BORRADOR_COD47",
                recurso_tipo="ConciliacionPlanilla",
                recurso_id=codigo,
                detalles=(
                    f"Borrador {codigo} período {payload.periodo} generado en estado EN_REVISION para "
                    f"{len(detalles_creados)} socios (proyección 4%: ${total_esperado:,.0f} CLP)."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        await db.refresh(conciliacion)
        for d in detalles_creados:
            await db.refresh(d)

        base = _conciliacion_to_out(conciliacion)
        return ConciliacionPlanillaDetalleOut(
            **base.model_dump(),
            detalles=[_detalle_to_out(d) for d in detalles_creados],
        )

    @classmethod
    async def confirmar_borrador_cod47(
        cls,
        db: AsyncSession,
        conciliacion_id: int,
        payload: ConfirmarBorradorIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> ConciliacionPlanillaDetalleOut:
        """Valida un borrador EN_REVISION con la planilla Excel/CSV editada, detecta cambios e impacta socios."""
        conciliacion = await db.scalar(
            select(ConciliacionPlanilla).where(ConciliacionPlanilla.id == conciliacion_id)
        )
        if not conciliacion:
            raise HTTPException(status_code=404, detail="Borrador de conciliación no encontrado.")
        if conciliacion.estado != "EN_REVISION":
            raise HTTPException(
                status_code=409,
                detail=f"La conciliación {conciliacion.codigo} ya fue confirmada (estado: {conciliacion.estado}).",
            )

        ya_confirmada = await db.scalar(
            select(ConciliacionPlanilla).where(
                ConciliacionPlanilla.periodo == conciliacion.periodo,
                ConciliacionPlanilla.estado != "EN_REVISION",
                ConciliacionPlanilla.id != conciliacion.id,
            )
        )
        if ya_confirmada:
            raise HTTPException(
                status_code=409,
                detail=f"El período {conciliacion.periodo} ya fue conciliado en {ya_confirmada.codigo}.",
            )

        # Eliminar detalles preliminares del borrador para reemplazarlos con el cruce validado
        detalles_previos = (
            await db.scalars(
                select(PagoAporteMensual).where(PagoAporteMensual.conciliacion_id == conciliacion.id)
            )
        ).all()
        mapa_esperado_borrador: Dict[str, int] = {
            _normalizar_rut(d.socio_rut): int(d.monto_esperado) for d in detalles_previos
        }
        for d_old in detalles_previos:
            await db.delete(d_old)
        await db.flush()

        return await cls._aplicar_cruce_y_confirmar(
            db=db,
            conciliacion=conciliacion,
            periodo=conciliacion.periodo,
            archivo_rrhh_nombre=payload.archivo_rrhh_nombre,
            monto_cartola_banco=payload.monto_cartola_banco,
            comprobante_banco_ref=payload.comprobante_banco_ref,
            observaciones=payload.observaciones or "",
            filas_cod47=payload.filas_cod47,
            usuario=usuario,
            ip_origen=ip_origen,
            mapa_esperado_previo=mapa_esperado_borrador,
            accion_audit="CONFIRMAR_CONCILIACION_COD47",
        )

    @classmethod
    async def listar_conciliaciones(
        cls, db: AsyncSession
    ) -> List[ConciliacionPlanillaOut]:
        rows = (
            await db.scalars(
                select(ConciliacionPlanilla).order_by(ConciliacionPlanilla.created_at.desc())
            )
        ).all()
        return [_conciliacion_to_out(c) for c in rows]

    @classmethod
    async def obtener_detalle_conciliacion(
        cls, db: AsyncSession, conciliacion_id: int
    ) -> ConciliacionPlanillaDetalleOut:
        conc = await db.scalar(
            select(ConciliacionPlanilla).where(ConciliacionPlanilla.id == conciliacion_id)
        )
        if not conc:
            raise HTTPException(status_code=404, detail="Conciliación de planilla no encontrada.")

        detalles = (
            await db.scalars(
                select(PagoAporteMensual)
                .where(PagoAporteMensual.conciliacion_id == conciliacion_id)
                .order_by(PagoAporteMensual.estado.desc(), PagoAporteMensual.socio_nombre.asc())
            )
        ).all()

        base = _conciliacion_to_out(conc)
        return ConciliacionPlanillaDetalleOut(
            **base.model_dump(),
            detalles=[_detalle_to_out(d) for d in detalles],
        )

    @classmethod
    async def procesar_conciliacion_cod47(
        cls,
        db: AsyncSession,
        payload: ConciliacionPlanillaIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> ConciliacionPlanillaDetalleOut:
        """Cruza la planilla RRHH (Cód. 47) contra el padrón de socios activos y el depósito BancoEstado."""
        ya_confirmada = await db.scalar(
            select(ConciliacionPlanilla).where(
                ConciliacionPlanilla.periodo == payload.periodo,
                ConciliacionPlanilla.estado != "EN_REVISION",
            )
        )
        if ya_confirmada:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"El período {payload.periodo} ya fue conciliado en {ya_confirmada.codigo}. "
                    "No se permiten conciliaciones duplicadas para un mismo período mensual."
                ),
            )

        correlativo = (
            await db.scalar(
                select(func.count(ConciliacionPlanilla.id)).where(
                    ConciliacionPlanilla.periodo == payload.periodo
                )
            )
            or 0
        ) + 1
        periodo_compact = payload.periodo.replace("-", "")
        codigo = f"CON-{periodo_compact}-{correlativo:03d}"
        while await db.scalar(select(ConciliacionPlanilla.id).where(ConciliacionPlanilla.codigo == codigo)):
            correlativo += 1
            codigo = f"CON-{periodo_compact}-{correlativo:03d}"

        conciliacion = ConciliacionPlanilla(
            codigo=codigo,
            periodo=payload.periodo,
            archivo_rrhh_nombre=payload.archivo_rrhh_nombre.strip() or "planilla_cod47.csv",
            monto_declarado_rrhh=0,
            monto_cartola_banco=int(payload.monto_cartola_banco),
            diferencia_clp=0,
            comprobante_banco_ref=payload.comprobante_banco_ref.strip(),
            observaciones=(payload.observaciones or "").strip(),
            registrado_por_id=usuario.id,
            registrado_por_nombre=usuario.nombre_completo,
            estado="EN_REVISION",
        )
        db.add(conciliacion)
        await db.flush()

        return await cls._aplicar_cruce_y_confirmar(
            db=db,
            conciliacion=conciliacion,
            periodo=payload.periodo,
            archivo_rrhh_nombre=payload.archivo_rrhh_nombre,
            monto_cartola_banco=payload.monto_cartola_banco,
            comprobante_banco_ref=payload.comprobante_banco_ref,
            observaciones=payload.observaciones or "",
            filas_cod47=payload.filas_cod47,
            usuario=usuario,
            ip_origen=ip_origen,
            mapa_esperado_previo=None,
            accion_audit="CONCILIAR_PLANILLA_COD47",
        )

    @classmethod
    async def _aplicar_cruce_y_confirmar(
        cls,
        db: AsyncSession,
        conciliacion: ConciliacionPlanilla,
        periodo: str,
        archivo_rrhh_nombre: str,
        monto_cartola_banco: int,
        comprobante_banco_ref: str,
        observaciones: str,
        filas_cod47: List,
        usuario: User,
        ip_origen: str,
        mapa_esperado_previo: Optional[Dict[str, int]],
        accion_audit: str,
    ) -> ConciliacionPlanillaDetalleOut:
        socios_activos = (
            await db.scalars(
                select(User).where(
                    User.rol == UserRole.SOCIO,
                    User.is_active == True,  # noqa: E712
                )
            )
        ).all()
        mapa_socios: Dict[str, User] = {_normalizar_rut(s.rut): s for s in socios_activos}

        mapa_filas: Dict[str, Dict] = {}
        monto_declarado_rrhh = 0
        for fila in filas_cod47:
            rut_norm = _normalizar_rut(fila.rut)
            if not rut_norm:
                continue
            monto_declarado_rrhh += int(fila.monto_descontado)
            if rut_norm in mapa_filas:
                mapa_filas[rut_norm]["monto_descontado"] += int(fila.monto_descontado)
            else:
                mapa_filas[rut_norm] = {
                    "rut_raw": fila.rut.strip(),
                    "nombre": (fila.nombre or "").strip(),
                    "monto_esperado": fila.monto_esperado,
                    "monto_descontado": int(fila.monto_descontado),
                    "observacion": (fila.observacion or "").strip(),
                }

        diferencia_clp = int(monto_cartola_banco) - int(monto_declarado_rrhh)
        conciliacion.archivo_rrhh_nombre = archivo_rrhh_nombre.strip() or conciliacion.archivo_rrhh_nombre
        conciliacion.monto_declarado_rrhh = monto_declarado_rrhh
        conciliacion.monto_cartola_banco = int(monto_cartola_banco)
        conciliacion.diferencia_clp = diferencia_clp
        conciliacion.comprobante_banco_ref = comprobante_banco_ref.strip()
        if observaciones.strip():
            conciliacion.observaciones = observaciones.strip()
        if conciliacion.codigo.startswith("REV-"):
            nuevo_cod = conciliacion.codigo.replace("REV-", "CON-", 1)
            if not await db.scalar(select(ConciliacionPlanilla.id).where(ConciliacionPlanilla.codigo == nuevo_cod)):
                conciliacion.codigo = nuevo_cod

        detalles_creados: List[PagoAporteMensual] = []
        ruts_procesados = set()
        al_dia = 0
        con_brecha = 0
        con_variacion_sueldo = 0

        # 1. Evaluar todos los socios activos contra la planilla RRHH y sincronizar su perfil
        for rut_norm, socio in mapa_socios.items():
            ruts_procesados.add(rut_norm)
            sueldo_base = int(getattr(socio, "sueldo_base_clp", None) or 750000)
            esperado_sistema = (
                mapa_esperado_previo[rut_norm]
                if (mapa_esperado_previo and rut_norm in mapa_esperado_previo)
                else _calcular_cuota_4pct(sueldo_base)
            )
            fila_rrhh = mapa_filas.get(rut_norm)
            if fila_rrhh:
                descontado = int(fila_rrhh["monto_descontado"])
                esperado = (
                    int(fila_rrhh["monto_esperado"])
                    if (fila_rrhh["monto_esperado"] is not None and not mapa_esperado_previo)
                    else esperado_sistema
                )
                diff = descontado - esperado
                estado_fila, sueldo_est, cambio_det, motivo = cls._clasificar_descuento_cod47(
                    esperado=esperado,
                    descontado=descontado,
                    observacion_usuario=fila_rrhh["observacion"],
                )
                if estado_fila == "AL_DIA":
                    al_dia += 1
                elif estado_fila == "VARIACION_SUELDO":
                    al_dia += 1
                    con_variacion_sueldo += 1
                else:
                    con_brecha += 1
            else:
                esperado = esperado_sistema
                descontado = 0
                diff = -esperado
                sueldo_est = None
                cambio_det = True
                estado_fila = "BRECHA"
                motivo = "Socio activo no figura con descuento Cód. 47 en la planilla RRHH."
                con_brecha += 1

            det = PagoAporteMensual(
                conciliacion_id=conciliacion.id,
                socio_id=socio.id,
                socio_rut=socio.rut,
                socio_nombre=socio.nombre_completo,
                periodo=periodo,
                sueldo_base_registrado=sueldo_base,
                sueldo_base_estimado_rrhh=sueldo_est,
                monto_esperado=esperado,
                monto_descontado_cod47=descontado,
                diferencia=diff,
                cambio_detectado=cambio_det,
                antiguedad_aplicada=False,
                estado=estado_fila,
                motivo_brecha=motivo,
            )
            db.add(det)
            detalles_creados.append(det)

        # 2. Incluir filas de RRHH cuyos RUN no estaban en el padrón de socios (visibilidad contable)
        for rut_norm, fila_rrhh in mapa_filas.items():
            if rut_norm in ruts_procesados:
                continue
            descontado = int(fila_rrhh["monto_descontado"])
            esperado = (
                int(fila_rrhh["monto_esperado"])
                if fila_rrhh["monto_esperado"] is not None
                else descontado
            )
            det = PagoAporteMensual(
                conciliacion_id=conciliacion.id,
                socio_id=None,
                socio_rut=fila_rrhh["rut_raw"],
                socio_nombre=fila_rrhh["nombre"] or "Funcionario sin ficha activa",
                periodo=periodo,
                sueldo_base_registrado=_estimar_sueldo_desde_cuota(esperado),
                sueldo_base_estimado_rrhh=None,
                monto_esperado=esperado,
                monto_descontado_cod47=descontado,
                diferencia=descontado - esperado,
                cambio_detectado=True,
                antiguedad_aplicada=False,
                estado="BRECHA",
                motivo_brecha="RUN descontado por RRHH pero sin ficha de socio activo en Bienestar.",
            )
            db.add(det)
            detalles_creados.append(det)
            con_brecha += 1

        conciliacion.total_socios_evaluados = len(detalles_creados)
        conciliacion.socios_al_dia = al_dia
        conciliacion.socios_con_brecha = con_brecha
        conciliacion.estado = (
            "CUADRADA" if (diferencia_clp == 0 and con_brecha == 0) else "CON_DIFERENCIA"
        )
        await db.flush()

        # 3. Sincronizar perfil de cada socio (meses_antiguedad + estado_previsional) con la conciliación ya confirmada
        for det in detalles_creados:
            if det.socio_id is not None:
                socio_obj = mapa_socios.get(_normalizar_rut(det.socio_rut))
                if socio_obj is not None:
                    await cls._sincronizar_perfil_socio_post_aporte(db, socio_obj, det)

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion=accion_audit,
                recurso_tipo="ConciliacionPlanilla",
                recurso_id=conciliacion.codigo,
                detalles=(
                    f"Conciliación {conciliacion.codigo} período {periodo}: RRHH ${monto_declarado_rrhh:,.0f} vs "
                    f"BancoEstado ${monto_cartola_banco:,.0f} (dif ${diferencia_clp:,.0f}). "
                    f"Al día: {al_dia} (variaciones salariales detectadas: {con_variacion_sueldo}), Brechas: {con_brecha}."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        await db.refresh(conciliacion)
        for d in detalles_creados:
            await db.refresh(d)

        base = _conciliacion_to_out(conciliacion)
        return ConciliacionPlanillaDetalleOut(
            **base.model_dump(),
            detalles=[_detalle_to_out(d) for d in detalles_creados],
        )

    @classmethod
    async def actualizar_sueldo_desde_aporte(
        cls,
        db: AsyncSession,
        aporte_id: int,
        payload: ActualizarSueldoDesdeAporteIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> PagoAporteMensualOut:
        """Actualiza el `sueldo_base_clp` del socio cuando la planilla RRHH detecta un aumento salarial."""
        aporte = await db.scalar(
            select(PagoAporteMensual).where(PagoAporteMensual.id == aporte_id)
        )
        if not aporte or not aporte.socio_id:
            raise HTTPException(status_code=404, detail="Aporte o socio asociado no encontrado.")

        socio = await db.scalar(select(User).where(User.id == aporte.socio_id))
        if not socio:
            raise HTTPException(status_code=404, detail="Perfil de socio no encontrado.")

        sueldo_anterior = int(getattr(socio, "sueldo_base_clp", None) or 750000)
        nuevo_sueldo = int(payload.nuevo_sueldo_base_clp)
        socio.sueldo_base_clp = nuevo_sueldo
        db.add(socio)

        nueva_cuota_esperada = _calcular_cuota_4pct(nuevo_sueldo)
        # Se preserva aporte.sueldo_base_registrado como trazabilidad del sueldo previo al cambio
        aporte.sueldo_base_estimado_rrhh = nuevo_sueldo
        aporte.monto_esperado = nueva_cuota_esperada
        aporte.diferencia = aporte.monto_descontado_cod47 - nueva_cuota_esperada
        if aporte.estado == "VARIACION_SUELDO" and abs(aporte.diferencia) <= 50:
            aporte.estado = "AL_DIA"
        aporte.motivo_brecha = (
            payload.observacion.strip()
            if (payload.observacion and payload.observacion.strip())
            else f"Sueldo base actualizado de ${sueldo_anterior:,.0f} a ${nuevo_sueldo:,.0f} CLP por validación RRHH."
        )
        aporte.regularizado_por_nombre = usuario.nombre_completo
        aporte.regularizado_at = datetime.now(timezone.utc)

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="ACTUALIZAR_SUELDO_BASE_DESDE_COD47",
                recurso_tipo="User",
                recurso_id=str(socio.id),
                detalles=(
                    f"Sueldo base de {socio.nombre_completo} ({socio.rut}) actualizado de "
                    f"${sueldo_anterior:,.0f} a ${nuevo_sueldo:,.0f} CLP (cuota 4%: ${nueva_cuota_esperada:,.0f}) "
                    f"desde conciliación período {aporte.periodo}."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        await db.refresh(aporte)
        return _detalle_to_out(aporte)

    @classmethod
    async def obtener_historial_4pct_socio(
        cls, db: AsyncSession, socio_id: int
    ) -> HistorialAporteSocioOut:
        """Devuelve la cartola consolidada de cotizaciones 4% y progreso de carencia de un socio."""
        socio = await db.scalar(select(User).where(User.id == socio_id))
        if not socio:
            raise HTTPException(status_code=404, detail="Socio no encontrado.")

        rows = (
            await db.execute(
                select(PagoAporteMensual, ConciliacionPlanilla.codigo)
                .join(ConciliacionPlanilla, PagoAporteMensual.conciliacion_id == ConciliacionPlanilla.id)
                .where(
                    PagoAporteMensual.socio_id == socio.id,
                    ConciliacionPlanilla.estado != "EN_REVISION",
                )
                .order_by(PagoAporteMensual.periodo.desc(), PagoAporteMensual.created_at.desc())
            )
        ).all()

        historial: List[HistorialAporteSocioItemOut] = []
        cuotas_ok = 0
        cuotas_brecha = 0
        total_aportado = 0
        for det, conc_codigo in rows:
            if det.estado in cls.ESTADOS_ACREDITAN_MES:
                cuotas_ok += 1
            elif det.estado == "BRECHA":
                cuotas_brecha += 1
            total_aportado += int(det.monto_descontado_cod47 or 0)
            historial.append(
                HistorialAporteSocioItemOut(
                    id=det.id,
                    conciliacion_id=det.conciliacion_id,
                    conciliacion_codigo=conc_codigo,
                    periodo=det.periodo,
                    sueldo_base_registrado=int(getattr(det, "sueldo_base_registrado", 750000) or 750000),
                    sueldo_base_estimado_rrhh=getattr(det, "sueldo_base_estimado_rrhh", None),
                    monto_esperado=det.monto_esperado,
                    monto_descontado_cod47=det.monto_descontado_cod47,
                    diferencia=det.diferencia,
                    estado=det.estado,
                    cambio_detectado=bool(getattr(det, "cambio_detectado", False)),
                    antiguedad_aplicada=bool(getattr(det, "antiguedad_aplicada", False)),
                    motivo_brecha=det.motivo_brecha or "",
                    regularizado_por_nombre=det.regularizado_por_nombre,
                    fecha_registro=det.created_at,
                )
            )

        sueldo_base = int(getattr(socio, "sueldo_base_clp", None) or 750000)
        meses = int(socio.meses_antiguedad or 0)
        carencia_req = int(settings.AFILIACION_MESES_CARENCIA or 6)
        return HistorialAporteSocioOut(
            socio_id=socio.id,
            socio_nombre=socio.nombre_completo,
            socio_rut=socio.rut,
            grado=getattr(socio, "grado", None) or "Grado 15",
            sueldo_base_clp=sueldo_base,
            cuota_4pct_esperada=_calcular_cuota_4pct(sueldo_base),
            meses_antiguedad=meses,
            antiguedad_texto=socio.antiguedad or _formatear_antiguedad(meses),
            meses_carencia_requeridos=carencia_req,
            habilitado_beneficios=meses >= carencia_req,
            estado_previsional=socio.estado_previsional or "Al día",
            cuotas_al_dia_count=cuotas_ok,
            cuotas_con_brecha_count=cuotas_brecha,
            total_aportado_clp=total_aportado,
            historial=historial,
        )

    @classmethod
    async def regularizar_aporte(
        cls,
        db: AsyncSession,
        aporte_id: int,
        payload: RegularizarAporteIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> PagoAporteMensualOut:
        aporte = await db.scalar(
            select(PagoAporteMensual).where(PagoAporteMensual.id == aporte_id)
        )
        if not aporte:
            raise HTTPException(status_code=404, detail="Registro de aporte mensual no encontrado.")

        aporte.estado = "REGULARIZADO"
        aporte.motivo_brecha = payload.motivo_regularizacion.strip()
        if payload.monto_regularizado is not None:
            aporte.monto_descontado_cod47 = int(payload.monto_regularizado)
            aporte.diferencia = aporte.monto_descontado_cod47 - aporte.monto_esperado
        aporte.regularizado_por_nombre = usuario.nombre_completo
        aporte.regularizado_at = datetime.now(timezone.utc)

        # Sincronizar perfil del socio (suma el mes regularizado idempotente y actualiza estado_previsional)
        if aporte.socio_id is not None:
            socio_obj = await db.scalar(select(User).where(User.id == aporte.socio_id))
            if socio_obj is not None:
                await cls._sincronizar_perfil_socio_post_aporte(db, socio_obj, aporte)

        # Actualizar contadores de la conciliación padre
        conc = await db.scalar(
            select(ConciliacionPlanilla).where(ConciliacionPlanilla.id == aporte.conciliacion_id)
        )
        if conc:
            brechas_restantes = (
                await db.scalar(
                    select(func.count(PagoAporteMensual.id)).where(
                        PagoAporteMensual.conciliacion_id == conc.id,
                        PagoAporteMensual.estado == "BRECHA",
                    )
                )
                or 0
            )
            # Restar 1 si la flush aún no reflejó el cambio en SQLite
            await db.flush()
            brechas_restantes = (
                await db.scalar(
                    select(func.count(PagoAporteMensual.id)).where(
                        PagoAporteMensual.conciliacion_id == conc.id,
                        PagoAporteMensual.estado == "BRECHA",
                    )
                )
                or 0
            )
            conc.socios_con_brecha = int(brechas_restantes)
            conc.socios_al_dia = max(0, conc.total_socios_evaluados - int(brechas_restantes))
            if brechas_restantes == 0:
                conc.estado = "REGULARIZADA" if conc.diferencia_clp != 0 else "CUADRADA"

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="REGULARIZAR_APORTE_COD47",
                recurso_tipo="PagoAporteMensual",
                recurso_id=f"{aporte.periodo}-{aporte.socio_rut}",
                detalles=(
                    f"Brecha regularizada para {aporte.socio_nombre} ({aporte.socio_rut}) "
                    f"período {aporte.periodo}: {aporte.motivo_brecha}"
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        await db.refresh(aporte)
        return _detalle_to_out(aporte)

    @classmethod
    async def listar_cheques_en_transito(
        cls, db: AsyncSession
    ) -> List[ChequeEnTransitoOut]:
        """Retorna cheques emitidos pendientes de cobro/recepción conforme, con alerta > 60 días."""
        stmt = (
            select(PagoReembolso, SolicitudReembolso, User)
            .join(SolicitudReembolso, PagoReembolso.solicitud_id == SolicitudReembolso.id)
            .join(User, SolicitudReembolso.socio_id == User.id)
            .where(
                PagoReembolso.recepcion_conforme == False,  # noqa: E712
                or_(
                    PagoReembolso.metodo_pago.ilike("%cheque%"),
                    PagoReembolso.metodo_pago.is_(None),
                    PagoReembolso.metodo_pago == "",
                ),
            )
            .order_by(PagoReembolso.fecha_pago.asc())
        )
        rows = (await db.execute(stmt)).all()
        hoy = date.today()
        salida: List[ChequeEnTransitoOut] = []
        for pago, sol, socio in rows:
            dias = 0
            if pago.fecha_pago:
                try:
                    f_emision = date.fromisoformat(pago.fecha_pago[:10])
                    dias = max(0, (hoy - f_emision).days)
                except ValueError:
                    dias = 0
            salida.append(
                ChequeEnTransitoOut(
                    solicitud_id=sol.id,
                    codigo_reembolso=sol.codigo,
                    socio_nombre=socio.nombre_completo,
                    socio_rut=socio.rut,
                    numero_cheque=pago.numero_cheque_o_transferencia or "",
                    banco_emisor=pago.banco_emisor or "BancoEstado",
                    monto_reembolso=int(sol.monto_reembolso),
                    fecha_emision=pago.fecha_pago or "",
                    dias_en_transito=dias,
                    alerta_60_dias=dias >= cls.DIAS_ALERTA_CHEQUE,
                )
            )
        return salida

    @classmethod
    async def listar_nominas_masivas_pendientes(
        cls, db: AsyncSession
    ) -> List[NominaMasivaPendienteOut]:
        """Lista las nóminas masivas (Bono Invierno / Navidad) pendientes de pago en cartola BancoEstado."""
        nominas = (
            await db.scalars(
                select(NominaMasiva)
                .where(NominaMasiva.estado.in_(("PENDIENTE_PAGO", "PAGO_PARCIAL", "APROBADA_TESORERIA")))
                .order_by(NominaMasiva.id.desc())
            )
        ).all()
        return [
            NominaMasivaPendienteOut(
                nomina_id=n.id,
                codigo=n.codigo or f"NOM-{n.id:04d}",
                tipo_bono=n.tipo_bono,
                titulo=n.titulo,
                periodo=n.periodo,
                total_socios_beneficiados=int(n.total_socios_beneficiados or 0),
                monto_unitario=int(n.monto_unitario or 0),
                monto_total_liquidado=int(n.monto_total_liquidado or 0),
                estado=n.estado,
                decreto_marco=n.decreto_marco,
                created_at=n.created_at.strftime("%d-%m-%Y %H:%M") if n.created_at else "",
            )
            for n in nominas
        ]

    @classmethod
    async def conciliar_cartola_bancoestado(
        cls,
        db: AsyncSession,
        payload: CartolaBancoEstadoIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> CartolaConciliacionResultOut:
        """Cruza movimientos de cartola BancoEstado contra cheques de reembolso y nóminas masivas de bonos."""
        stmt = (
            select(PagoReembolso, SolicitudReembolso, User)
            .join(SolicitudReembolso, PagoReembolso.solicitud_id == SolicitudReembolso.id)
            .join(User, SolicitudReembolso.socio_id == User.id)
            .where(PagoReembolso.recepcion_conforme == False)  # noqa: E712
        )
        pendientes = (await db.execute(stmt)).all()

        # Mapa por (numero_cheque_normalizado, monto_reembolso)
        mapa_pendientes = {}
        for pago, sol, socio in pendientes:
            num_norm = _normalizar_numero_cheque(pago.numero_cheque_o_transferencia)
            if num_norm:
                mapa_pendientes[(num_norm, int(sol.monto_reembolso))] = (pago, sol, socio)

        # Cargar nóminas masivas pendientes de pago junto con sus detalles
        nominas_pendientes = list(
            (
                await db.scalars(
                    select(NominaMasiva)
                    .where(NominaMasiva.estado.in_(("PENDIENTE_PAGO", "PAGO_PARCIAL", "APROBADA_TESORERIA")))
                    .options(selectinload(NominaMasiva.detalles))
                    .order_by(NominaMasiva.id.asc())
                )
            ).all()
        )

        conciliados: List[ChequeConciliadoOut] = []
        nominas_conciliadas: List[NominaMasivaConciliadaOut] = []
        nominas_cerradas_ids: set[int] = set()
        sin_coincidencia = 0
        monto_total = 0
        ahora = datetime.now(timezone.utc)

        def _parse_fecha(raw: str) -> date:
            if raw:
                try:
                    return date.fromisoformat(raw.strip()[:10])
                except ValueError:
                    pass
            return date.today()

        for mov in payload.movimientos:
            doc_raw = (mov.numero_documento or "").strip()
            desc_raw = (mov.descripcion or "").strip()
            monto_mov = int(mov.monto_cargo)
            fecha_cobro_str = doc_date = _parse_fecha(mov.fecha).isoformat()

            # 1. Intentar cruce por cheque de reembolso médico
            num_doc = _normalizar_numero_cheque(doc_raw)
            if not num_doc:
                num_doc = _extraer_cheque_de_texto(desc_raw)
            clave = (num_doc, monto_mov)
            match = mapa_pendientes.pop(clave, None) if num_doc else None
            if match:
                pago, sol, socio = match
                pago.recepcion_conforme = True
                pago.recepcion_conforme_at = ahora
                monto_total += int(sol.monto_reembolso)
                conciliados.append(
                    ChequeConciliadoOut(
                        solicitud_id=sol.id,
                        codigo_reembolso=sol.codigo,
                        socio_nombre=socio.nombre_completo,
                        numero_cheque=pago.numero_cheque_o_transferencia,
                        monto_reembolso=int(sol.monto_reembolso),
                        fecha_cobro_banco=fecha_cobro_str,
                    )
                )
                continue

            # 2. Intentar cruce por Lote Completo de Nómina Masiva (Invierno / Navidad)
            doc_up = doc_raw.upper()
            desc_up = desc_raw.upper()
            nomina_match: Optional[NominaMasiva] = None

            for nom in nominas_pendientes:
                if nom.id in nominas_cerradas_ids:
                    continue
                cod_nom = (nom.codigo or f"NOM-{nom.id:04d}").upper()
                cod_alt = f"NOM-{nom.id:04d}".upper()
                coincide_codigo = (
                    (doc_up and (cod_nom in doc_up or cod_alt in doc_up))
                    or (desc_up and (cod_nom in desc_up or cod_alt in desc_up))
                )
                if coincide_codigo and monto_mov == int(nom.monto_total_liquidado or 0):
                    nomina_match = nom
                    break

            # Fallback unívoco por monto total exacto si la cartola bancaria no trae el código interno del lote
            if nomina_match is None and monto_mov > 0:
                candidatas = [
                    nom
                    for nom in nominas_pendientes
                    if nom.id not in nominas_cerradas_ids
                    and int(nom.monto_total_liquidado or 0) == monto_mov
                ]
                if len(candidatas) == 1:
                    nomina_match = candidatas[0]

            if nomina_match is not None:
                cod_nom = nomina_match.codigo or f"NOM-{nomina_match.id:04d}"
                ref_banco = (doc_raw or cod_nom)[:100]
                nomina_match.estado = "PAGADA"
                nomina_match.comprobante_banco_ref = ref_banco
                nomina_match.fecha_pago_banco = _parse_fecha(doc_date)
                nomina_match.conciliado_por_id = usuario.id
                nominas_cerradas_ids.add(nomina_match.id)

                habilitados = [d for d in nomina_match.detalles if d.cumple_antiguedad]
                for det in habilitados:
                    det.estado_pago = "PAGADO"
                    if doc_raw:
                        det.numero_cheque = doc_raw[:60]

                solicitudes_lote = (
                    await db.scalars(
                        select(SolicitudBeneficio).where(
                            SolicitudBeneficio.nomina_masiva_id == nomina_match.id
                        )
                    )
                ).all()
                for sb in solicitudes_lote:
                    sb.estado = "LIQUIDADO"
                    sb.fecha_liquidacion = ahora
                    sb.liquidado_por_id = usuario.id
                    if doc_raw:
                        sb.numero_cheque = doc_raw[:60]

                monto_nom = int(nomina_match.monto_total_liquidado or 0)
                monto_total += monto_nom
                nominas_conciliadas.append(
                    NominaMasivaConciliadaOut(
                        nomina_id=nomina_match.id,
                        codigo=cod_nom,
                        titulo=nomina_match.titulo,
                        periodo=nomina_match.periodo,
                        socios_pagados=len(habilitados),
                        monto_total_pagado=monto_nom,
                        fecha_pago_banco=fecha_cobro_str,
                        referencia_banco=ref_banco,
                    )
                )
                continue

            # 3. Intentar cruce por línea individual de nómina masiva (si pagaron 1 a 1 en cartola)
            rut_desc_clean = _normalizar_rut(desc_raw)
            detalle_match: Optional[tuple[NominaMasiva, DetalleNominaMasiva]] = None
            for nom in nominas_pendientes:
                if nom.id in nominas_cerradas_ids:
                    continue
                for det in nom.detalles:
                    if not det.cumple_antiguedad or det.estado_pago == "PAGADO":
                        continue
                    if int(det.monto or 0) != monto_mov:
                        continue
                    ref_det = (det.numero_cheque or "").upper()
                    rut_det = _normalizar_rut(det.rut)
                    if (
                        (ref_det and (ref_det in doc_up or ref_det in desc_up))
                        or (rut_det and rut_det in rut_desc_clean)
                    ):
                        detalle_match = (nom, det)
                        break
                if detalle_match:
                    break

            if detalle_match is not None:
                nom_p, det_p = detalle_match
                det_p.estado_pago = "PAGADO"
                if doc_raw:
                    det_p.numero_cheque = doc_raw[:60]
                if det_p.socio_id:
                    sb_ind = await db.scalar(
                        select(SolicitudBeneficio).where(
                            SolicitudBeneficio.nomina_masiva_id == nom_p.id,
                            SolicitudBeneficio.socio_id == det_p.socio_id,
                        )
                    )
                    if sb_ind:
                        sb_ind.estado = "LIQUIDADO"
                        sb_ind.fecha_liquidacion = ahora
                        sb_ind.liquidado_por_id = usuario.id
                        if doc_raw:
                            sb_ind.numero_cheque = doc_raw[:60]
                monto_total += monto_mov

                # Si se completaron todos los pagos de esa nómina, cerrarla automáticamente como PAGADA
                pend_rest = [
                    d for d in nom_p.detalles if d.cumple_antiguedad and d.estado_pago != "PAGADO"
                ]
                if not pend_rest:
                    cod_nom = nom_p.codigo or f"NOM-{nom_p.id:04d}"
                    nom_p.estado = "PAGADA"
                    nom_p.comprobante_banco_ref = (doc_raw or cod_nom)[:100]
                    nom_p.fecha_pago_banco = _parse_fecha(doc_date)
                    nom_p.conciliado_por_id = usuario.id
                    nominas_cerradas_ids.add(nom_p.id)
                    nominas_conciliadas.append(
                        NominaMasivaConciliadaOut(
                            nomina_id=nom_p.id,
                            codigo=cod_nom,
                            titulo=nom_p.titulo,
                            periodo=nom_p.periodo,
                            socios_pagados=sum(1 for d in nom_p.detalles if d.cumple_antiguedad),
                            monto_total_pagado=int(nom_p.monto_total_liquidado or 0),
                            fecha_pago_banco=fecha_cobro_str,
                            referencia_banco=nom_p.comprobante_banco_ref or cod_nom,
                        )
                    )
                continue

            sin_coincidencia += 1

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="CONCILIAR_CARTOLA_BANCOESTADO",
                recurso_tipo="CartolaBancoEstado",
                recurso_id=payload.archivo_nombre[:60],
                detalles=(
                    f"Cartola {payload.archivo_nombre}: {len(conciliados)} cheque(s) de reembolso y "
                    f"{len(nominas_conciliadas)} nómina(s) masiva(s) conciliadas a PAGADO por "
                    f"${monto_total:,.0f} CLP ({sin_coincidencia} movimientos sin cruce)."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()

        return CartolaConciliacionResultOut(
            archivo_nombre=payload.archivo_nombre,
            total_movimientos_leidos=len(payload.movimientos),
            total_cheques_conciliados=len(conciliados),
            monto_total_conciliado=monto_total,
            cheques_conciliados=conciliados,
            total_nominas_conciliadas=len(nominas_conciliadas),
            nominas_conciliadas=nominas_conciliadas,
            sin_coincidencia=sin_coincidencia,
        )

    # [TEMPORAL_PRUEBAS] Quitar método antes de la entrega final del proyecto
    @classmethod
    async def revertir_planilla_pruebas(
        cls,
        db: AsyncSession,
        planilla_id: int,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> Dict[str, object]:
        """Deshace atómicamente una planilla (borrador o confirmada) restaurando antigüedad, sueldo base y caja."""
        planilla = await db.scalar(
            select(ConciliacionPlanilla).where(ConciliacionPlanilla.id == planilla_id)
        )
        if not planilla:
            raise HTTPException(
                status_code=404,
                detail="Planilla de conciliación no encontrada.",
            )

        detalles = (
            await db.scalars(
                select(PagoAporteMensual).where(
                    PagoAporteMensual.conciliacion_id == planilla.id
                )
            )
        ).all()

        codigo = planilla.codigo
        periodo = planilla.periodo
        estado_previo = planilla.estado
        monto_banco_revertido = int(planilla.monto_cartola_banco or 0)

        socios_afectados_ids = sorted({d.socio_id for d in detalles if d.socio_id is not None})
        socios_map: Dict[int, User] = {}
        if socios_afectados_ids:
            socios_rows = (
                await db.scalars(select(User).where(User.id.in_(socios_afectados_ids)))
            ).all()
            socios_map = {s.id: s for s in socios_rows}

        meses_revertidos = 0
        sueldos_restaurados = 0
        for det in detalles:
            socio = socios_map.get(det.socio_id) if det.socio_id is not None else None
            if socio is not None:
                if bool(getattr(det, "antiguedad_aplicada", False)):
                    nuevos_meses = max(0, int(socio.meses_antiguedad or 0) - 1)
                    socio.meses_antiguedad = nuevos_meses
                    socio.antiguedad = _formatear_antiguedad(nuevos_meses)
                    meses_revertidos += 1
                sueldo_orig = int(getattr(det, "sueldo_base_registrado", 0) or 0)
                if (
                    bool(getattr(det, "cambio_detectado", False))
                    and sueldo_orig > 0
                    and int(socio.sueldo_base_clp or 0) != sueldo_orig
                ):
                    socio.sueldo_base_clp = sueldo_orig
                    sueldos_restaurados += 1
            await db.delete(det)

        await db.delete(planilla)
        await db.flush()

        # Recalcular estado_previsional de los socios afectados según las brechas que permanezcan en otros períodos
        for socio_id, socio in socios_map.items():
            brechas_restantes = await db.scalar(
                select(func.count(PagoAporteMensual.id))
                .join(
                    ConciliacionPlanilla,
                    ConciliacionPlanilla.id == PagoAporteMensual.conciliacion_id,
                )
                .where(
                    PagoAporteMensual.socio_id == socio_id,
                    PagoAporteMensual.estado == "BRECHA",
                    ConciliacionPlanilla.estado != "EN_REVISION",
                )
            ) or 0
            socio.estado_previsional = "Con brecha" if brechas_restantes > 0 else "Al día"

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="FINANZAS",
                accion="REVERTIR_PLANILLA_CONCILIACION_PRUEBAS",
                recurso_tipo="ConciliacionPlanilla",
                recurso_id=codigo,
                detalles=(
                    f"[TEMPORAL_PRUEBAS] Planilla {codigo} (Período {periodo}, estado {estado_previo}) revertida "
                    f"por {usuario.nombre_completo}: depósito descontado ${monto_banco_revertido:,.0f} CLP, "
                    f"{meses_revertidos} mes(es) de antigüedad restaurado(s), "
                    f"{sueldos_restaurados} sueldo(s) base restaurado(s)."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        return {
            "ok": True,
            "codigo": codigo,
            "periodo": periodo,
            "estado_previo": estado_previo,
            "monto_revertido_clp": monto_banco_revertido,
            "meses_antiguedad_revertidos": meses_revertidos,
            "sueldos_base_restaurados": sueldos_restaurados,
        }
