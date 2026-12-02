"""Pruebas integrales del flujo de Control Financiero vinculado al Perfil del Socio (4% Código 47)."""
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, User, UserRole
from app.schemas.finanzas import (
    ActualizarSueldoDesdeAporteIn,
    BorradorConciliacionIn,
    ConfirmarBorradorIn,
    FilaCod47In,
    RegularizarAporteIn,
)
from app.services.conciliacion_service import ConciliacionService
from app.services.finanzas_service import FinanzasService


@pytest.mark.asyncio
async def test_borrador_en_revision_no_impacta_hasta_confirmar_y_habilita_socio_en_6_meses(
    db_session: AsyncSession, usuario_admin: User
):
    """Un socio de 0 meses pasa a Habilitado (6 meses) y 'Al día' tras 6 conciliaciones confirmadas."""
    socio = User(
        rut="19.123.456-K",
        email="nuevo.carencia@mperalillo.cl",
        nombre_completo="Sofía Carrasco Morales",
        hashed_password="hashed_dummy_password",
        rol=UserRole.SOCIO,
        is_active=True,
        departamento="DIDECO",
        grado="Grado 15",
        sueldo_base_clp=750000,
        antiguedad="0 Meses",
        meses_antiguedad=0,
        estado_previsional="Al día",
    )
    db_session.add(socio)
    await db_session.commit()
    await db_session.refresh(socio)

    # 1. Generar borrador EN_REVISION para 2026-01 -> NO suma meses ni ingresos aún
    borrador = await ConciliacionService.generar_borrador_mensual(
        db_session,
        BorradorConciliacionIn(periodo="2026-01"),
        usuario_admin,
    )
    assert borrador.estado == "EN_REVISION"
    assert borrador.monto_declarado_rrhh == 30000  # 4% de $750.000
    assert len(borrador.detalles) == 1
    assert borrador.detalles[0].estado == "PENDIENTE_REVISION"

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 0
    estado_fin_prev = await FinanzasService.obtener_estado_financiero(db_session, anio_fiscal=2026)
    assert estado_fin_prev["total_cuotas_4pct_conciliadas"] == 0
    assert estado_fin_prev["fondo_general"] == 0

    # 2. Confirmar 2026-01 -> suma +1 mes y suma $30.000 al Dashboard
    confirmada = await ConciliacionService.confirmar_borrador_cod47(
        db_session,
        borrador.id,
        ConfirmarBorradorIn(
            archivo_rrhh_nombre="Borrador_2026-01_validado.csv",
            monto_cartola_banco=30000,
            comprobante_banco_ref="TRF-BE-202601",
            filas_cod47=[
                FilaCod47In(
                    rut=socio.rut,
                    nombre=socio.nombre_completo,
                    monto_esperado=30000,
                    monto_descontado=30000,
                )
            ],
        ),
        usuario_admin,
    )
    assert confirmada.estado == "CUADRADA"
    assert confirmada.detalles[0].estado == "AL_DIA"
    assert confirmada.detalles[0].antiguedad_aplicada is True

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 1
    assert socio.estado_previsional == "Al día"

    # 3. Intentar regenerar borrador para período ya confirmado -> 409 Conflict
    with pytest.raises(HTTPException) as exc_dup:
        await ConciliacionService.generar_borrador_mensual(
            db_session,
            BorradorConciliacionIn(periodo="2026-01"),
            usuario_admin,
        )
    assert exc_dup.value.status_code == 409

    # 4. Completar meses 2026-02 a 2026-06 -> socio llega a 6 meses y queda Habilitado
    for mes in ("2026-02", "2026-03", "2026-04", "2026-05", "2026-06"):
        b = await ConciliacionService.generar_borrador_mensual(
            db_session, BorradorConciliacionIn(periodo=mes), usuario_admin
        )
        await ConciliacionService.confirmar_borrador_cod47(
            db_session,
            b.id,
            ConfirmarBorradorIn(
                monto_cartola_banco=30000,
                comprobante_banco_ref=f"TRF-BE-{mes}",
                filas_cod47=[
                    FilaCod47In(
                        rut=socio.rut,
                        nombre=socio.nombre_completo,
                        monto_esperado=30000,
                        monto_descontado=30000,
                    )
                ],
            ),
            usuario_admin,
        )

    cartola = await ConciliacionService.obtener_historial_4pct_socio(db_session, socio.id)
    assert cartola.meses_antiguedad == 6
    assert cartola.habilitado_beneficios is True
    assert cartola.estado_previsional == "Al día"
    assert cartola.cuotas_al_dia_count == 6
    assert cartola.total_aportado_clp == 180000
    assert len(cartola.historial) == 6


@pytest.mark.asyncio
async def test_deteccion_aumento_salarial_y_ciclo_brecha_regularizacion(
    db_session: AsyncSession, usuario_admin: User
):
    """Detecta aumento salarial (VARIACION_SUELDO), permite actualizar sueldo_base y gestiona brechas."""
    socio = User(
        rut="18.222.333-K",
        email="variacion.sueldo@mperalillo.cl",
        nombre_completo="Diego Muñoz Fuentes",
        hashed_password="hashed_dummy_password",
        rol=UserRole.SOCIO,
        is_active=True,
        departamento="Obras",
        grado="Grado 15",
        sueldo_base_clp=750000,  # 4% esperado = $30.000
        antiguedad="2 Meses",
        meses_antiguedad=2,
        estado_previsional="Al día",
    )
    db_session.add(socio)
    await db_session.commit()
    await db_session.refresh(socio)

    # 1. Mes 2026-07: RRHH descuenta $36.000 (4% de $900.000) -> detecta VARIACION_SUELDO
    b1 = await ConciliacionService.generar_borrador_mensual(
        db_session, BorradorConciliacionIn(periodo="2026-07"), usuario_admin
    )
    c1 = await ConciliacionService.confirmar_borrador_cod47(
        db_session,
        b1.id,
        ConfirmarBorradorIn(
            monto_cartola_banco=36000,
            comprobante_banco_ref="TRF-BE-202607",
            filas_cod47=[
                FilaCod47In(
                    rut=socio.rut,
                    nombre=socio.nombre_completo,
                    monto_esperado=30000,
                    monto_descontado=36000,
                )
            ],
        ),
        usuario_admin,
    )
    det_var = c1.detalles[0]
    assert det_var.estado == "VARIACION_SUELDO"
    assert det_var.cambio_detectado is True
    assert det_var.sueldo_base_estimado_rrhh == 900000
    assert det_var.antiguedad_aplicada is True

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 3

    # 2. Actualizar sueldo base del socio en 1 clic -> $900.000 + AuditLog
    det_act = await ConciliacionService.actualizar_sueldo_desde_aporte(
        db_session,
        det_var.id,
        ActualizarSueldoDesdeAporteIn(nuevo_sueldo_base_clp=900000),
        usuario_admin,
    )
    assert det_act.estado == "AL_DIA"
    assert det_act.monto_esperado == 36000
    await db_session.refresh(socio)
    assert socio.sueldo_base_clp == 900000
    log_sueldo = await db_session.scalar(
        select(AuditLog).where(AuditLog.accion == "ACTUALIZAR_SUELDO_BASE_DESDE_COD47")
    )
    assert log_sueldo is not None

    # 3. Mes 2026-08: RRHH descuenta $0 (licencia) -> BRECHA, NO suma mes y socio queda 'Con brecha'
    b2 = await ConciliacionService.generar_borrador_mensual(
        db_session, BorradorConciliacionIn(periodo="2026-08"), usuario_admin
    )
    assert b2.detalles[0].monto_esperado == 36000  # Ya usa el nuevo sueldo base $900.000!
    c2 = await ConciliacionService.confirmar_borrador_cod47(
        db_session,
        b2.id,
        ConfirmarBorradorIn(
            monto_cartola_banco=0,
            comprobante_banco_ref="TRF-BE-202608",
            filas_cod47=[
                FilaCod47In(
                    rut=socio.rut,
                    nombre=socio.nombre_completo,
                    monto_esperado=36000,
                    monto_descontado=0,
                    observacion="Licencia médica mes completo",
                )
            ],
        ),
        usuario_admin,
    )
    det_brecha = c2.detalles[0]
    assert det_brecha.estado == "BRECHA"
    assert det_brecha.antiguedad_aplicada is False

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 3  # NO sumó el mes impago
    assert socio.estado_previsional == "Con brecha"

    # 4. Regularizar brecha -> suma +1 mes (llega a 4) y vuelve a 'Al día'
    det_reg = await ConciliacionService.regularizar_aporte(
        db_session,
        det_brecha.id,
        RegularizarAporteIn(
            motivo_regularizacion="Pago directo en Tesorería comprobante #881",
            monto_regularizado=36000,
        ),
        usuario_admin,
    )
    assert det_reg.estado == "REGULARIZADO"
    assert det_reg.antiguedad_aplicada is True

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 4
    assert socio.estado_previsional == "Al día"


@pytest.mark.asyncio
async def test_revertir_planilla_pruebas_restaura_caja_meses_y_sueldo_base(
    db_session: AsyncSession, usuario_admin: User
) -> None:
    """Valida que la acción temporal de pruebas deshaga completamente caja, +1 mes y sueldo base actualizado."""
    socio = User(
        rut="18.765.432-K",
        email="pruebas.revert@mperalillo.cl",
        nombre_completo="Socio Reversión Pruebas",
        hashed_password="hash_pruebas_revert",
        rol=UserRole.SOCIO,
        is_active=True,
        departamento="Finanzas",
        meses_antiguedad=5,
        antiguedad="5 Meses",
        sueldo_base_clp=750000,
        grado="Grado 15",
        estado_previsional="Al día",
    )
    db_session.add(socio)
    await db_session.commit()
    await db_session.refresh(socio)

    # 1. Generar borrador 2026-09 y confirmar con aumento salarial ($36.000 = 4% de $900.000)
    borrador = await ConciliacionService.generar_borrador_mensual(
        db_session, BorradorConciliacionIn(periodo="2026-09"), usuario_admin
    )
    confirmada = await ConciliacionService.confirmar_borrador_cod47(
        db_session,
        borrador.id,
        ConfirmarBorradorIn(
            monto_cartola_banco=36000,
            comprobante_banco_ref="TRF-PRUEBA-REV",
            filas_cod47=[
                FilaCod47In(
                    rut=socio.rut,
                    nombre=socio.nombre_completo,
                    monto_esperado=30000,
                    monto_descontado=36000,
                )
            ],
        ),
        usuario_admin,
    )
    det = confirmada.detalles[0]
    assert det.estado == "VARIACION_SUELDO"
    await ConciliacionService.actualizar_sueldo_desde_aporte(
        db_session,
        det.id,
        ActualizarSueldoDesdeAporteIn(nuevo_sueldo_base_clp=900000),
        usuario_admin,
    )

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 6
    assert socio.sueldo_base_clp == 900000
    estado_antes = await FinanzasService.obtener_estado_financiero(db_session, anio_fiscal=2026)
    assert estado_antes["total_cuotas_4pct_conciliadas"] == 36000

    # 2. Revertir la planilla en Modo Pruebas
    res_rev = await ConciliacionService.revertir_planilla_pruebas(
        db_session, confirmada.id, usuario_admin
    )
    assert res_rev["ok"] is True
    assert res_rev["monto_revertido_clp"] == 36000
    assert res_rev["meses_antiguedad_revertidos"] == 1
    assert res_rev["sueldos_base_restaurados"] == 1

    await db_session.refresh(socio)
    assert socio.meses_antiguedad == 5
    assert socio.antiguedad == "5 Meses"
    assert socio.sueldo_base_clp == 750000
    assert socio.estado_previsional == "Al día"

    estado_despues = await FinanzasService.obtener_estado_financiero(db_session, anio_fiscal=2026)
    assert estado_despues["total_cuotas_4pct_conciliadas"] == 0
    assert estado_despues["fondo_general"] == 0

    # 3. Debe permitir generar nuevamente el mismo período 2026-09 sin 409
    re_borrador = await ConciliacionService.generar_borrador_mensual(
        db_session, BorradorConciliacionIn(periodo="2026-09"), usuario_admin
    )
    assert re_borrador.estado == "EN_REVISION"
    assert re_borrador.detalles[0].monto_esperado == 30000


def test_clasificar_descuento_ignora_texto_plantilla_por_defecto_en_aumento_salarial() -> None:
    """Si RRHH edita solo Monto_Descontado_Cod47 (ej. $50.000) dejando el texto guía de plantilla, genera diagnóstico claro."""
    estado, sueldo_est, cambio, motivo = ConciliacionService._clasificar_descuento_cod47(
        esperado=30000,
        descontado=50000,
        observacion_usuario="Descuento normal Cód. 47 (editar si hubo cambio en RRHH)",
    )
    assert estado == "VARIACION_SUELDO"
    assert sueldo_est == 1250000
    assert cambio is True
    assert "Posible aumento salarial detectado" in motivo
    assert "1,250,000" in motivo
