"""Pruebas end-to-end del ciclo completo de Bonos Masivos (Invierno / Navidad):
simulación (Opción 1-A), emisión PENDIENTE_PAGO, ocultamiento al socio hasta el pago (Opción 2-A),
exportación Excel/CSV bancario, conciliación por Cartola BancoEstado a PAGADA y reversión de pruebas.
"""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.beneficios import get_movimientos_compat, get_solicitudes
from app.models import (
    AuditLog,
    DetalleNominaMasiva,
    NominaMasiva,
    ParametroSistema,
    SolicitudBeneficio,
    User,
    UserRole,
)
from app.schemas.beneficios import EjecutarNominaRequest, SimularNominaRequest
from app.schemas.finanzas import CartolaBancoEstadoIn, MovimientoCartolaIn
from app.services.beneficios_service import BeneficiosService
from app.services.conciliacion_service import ConciliacionService


@pytest.mark.asyncio
async def test_flujo_completo_bono_navidad_masivo_excel_y_cartola_pagado(
    db_session: AsyncSession,
    socio_habilitado: User,
    socio_nuevo: User,
    usuario_admin: User,
    param_grado_15: ParametroSistema,
) -> None:
    """Valida: 1) Inclusión automática de Socios + Directiva/Admin (excluye solo SUPERUSUARIO), 2) PENDIENTE_PAGO oculto al socio, 3) Excel, 4) Cartola -> PAGADA/LIQUIDADO."""
    # Crear un SUPERUSUARIO técnico para confirmar que es el único excluido del bono masivo
    super_tech = User(
        rut="19.999.999-2",
        email="root.ti@mperalillo.cl",
        nombre_completo="Soporte Root TI",
        hashed_password="hash_root_dummy",
        rol=UserRole.SUPERUSUARIO,
        is_superuser=True,
        is_active=True,
        departamento="TI",
        meses_antiguedad=120,
    )
    db_session.add(super_tech)
    await db_session.commit()

    # 1. Simular Bono de Navidad (12.5% G15 = $93.750): incluye automáticamente a socio_habilitado y usuario_admin
    sim = await BeneficiosService.simular_nomina_masiva(
        db_session,
        SimularNominaRequest(
            tipo_bono="navidad",
            periodo="Diciembre 2026",
            porcentaje=12.5,
        ),
    )
    assert sim.incluir_directiva is True
    assert sim.total_socios_evaluados == 3  # socio_habilitado, socio_nuevo y usuario_admin (no SUPERUSUARIO)
    assert sim.total_socios_beneficiados == 2  # socio_habilitado y usuario_admin (>= 6 meses)
    assert sim.total_socios_excluidos == 1  # socio_nuevo (< 6 meses)
    assert sim.monto_unitario == 93750
    assert sim.monto_total_requerido == 187500
    assert all(it.socio_id != super_tech.id for it in sim.items)
    assert any(it.socio_id == usuario_admin.id and it.cumple_antiguedad for it in sim.items)

    # 2. Emitir nómina masiva en estado PENDIENTE_PAGO
    nomina = await BeneficiosService.ejecutar_nomina_masiva(
        db_session,
        usuario_admin,
        EjecutarNominaRequest(
            tipo_bono="navidad",
            titulo=sim.titulo,
            periodo="Diciembre 2026",
            porcentaje=12.5,
            decreto_marco=sim.decreto_marco,
            acuerdo_directorio_acta="Acta N° 12/2026",
            detalles=sim.items,
        ),
    )
    assert nomina.codigo is not None and nomina.codigo.startswith("MAS-NAV-2026-")
    assert nomina.estado == "PENDIENTE_PAGO"
    assert nomina.monto_total_liquidado == 187500

    # Prevenir duplicado del mismo tipo_bono + periodo -> HTTP 409
    with pytest.raises(HTTPException) as exc_dup:
        await BeneficiosService.ejecutar_nomina_masiva(
            db_session,
            usuario_admin,
            EjecutarNominaRequest(
                tipo_bono="navidad",
                titulo=sim.titulo,
                periodo="Diciembre 2026",
                porcentaje=12.5,
                detalles=sim.items,
            ),
        )
    assert exc_dup.value.status_code == 409

    # Verificar que SolicitudBeneficio quedó APROBADO (no LIQUIDADO aún) y oculta al socio (Opción 2-A)
    sol_bd = await db_session.scalar(
        select(SolicitudBeneficio).where(SolicitudBeneficio.nomina_masiva_id == nomina.id)
    )
    assert sol_bd is not None
    assert sol_bd.estado == "APROBADO"

    lista_socio_antes = await get_solicitudes(
        modo="socio", user=socio_habilitado, db=db_session
    )
    assert all(s.nomina_masiva_id != nomina.id for s in lista_socio_antes)
    movs_antes = await get_movimientos_compat(modo="socio", user=socio_habilitado, db=db_session)
    assert len(movs_antes) == 0

    # En Vista Admin sí es visible y en Finanzas figura como nómina pendiente
    lista_admin = await get_solicitudes(modo="admin", user=usuario_admin, db=db_session)
    assert any(s.nomina_masiva_id == nomina.id for s in lista_admin)
    pendientes_fin = await ConciliacionService.listar_nominas_masivas_pendientes(db_session)
    assert len(pendientes_fin) == 1
    assert pendientes_fin[0].codigo == nomina.codigo
    assert pendientes_fin[0].monto_total_liquidado == 187500

    # 3. Exportar Excel/CSV bancario y verificar contenido
    nombre_csv, bytes_csv = await BeneficiosService.exportar_nomina_pago_excel_csv(
        db_session, nomina.id
    )
    assert nombre_csv == f"Nomina_Pago_Masivo_{nomina.codigo}.csv"
    texto_csv = bytes_csv.decode("utf-8-sig")
    assert socio_habilitado.rut in texto_csv
    assert "93750" in texto_csv
    assert "PENDIENTE_PAGO" in texto_csv

    # 4. Subir Cartola en Finanzas por el monto exacto y código del lote -> PAGADA / LIQUIDADO
    cartola_res = await ConciliacionService.conciliar_cartola_bancoestado(
        db_session,
        CartolaBancoEstadoIn(
            archivo_nombre="Cartola_Dic2026_Bancos.csv",
            movimientos=[
                MovimientoCartolaIn(
                    fecha=date.today().isoformat(),
                    descripcion=f"TRANSFERENCIA MASIVA {nomina.codigo} BONO NAVIDAD",
                    numero_documento=nomina.codigo,
                    monto_cargo=187500,
                )
            ],
        ),
        usuario_admin,
        ip_origen="10.0.0.5",
    )
    assert cartola_res.total_nominas_conciliadas == 1
    assert cartola_res.monto_total_conciliado == 187500
    assert cartola_res.sin_coincidencia == 0
    assert cartola_res.nominas_conciliadas[0].codigo == nomina.codigo

    await db_session.refresh(nomina)
    await db_session.refresh(sol_bd)
    det_bd = await db_session.scalar(
        select(DetalleNominaMasiva).where(
            DetalleNominaMasiva.nomina_id == nomina.id,
            DetalleNominaMasiva.cumple_antiguedad == True,  # noqa: E712
        )
    )
    assert nomina.estado == "PAGADA"
    assert det_bd is not None and det_bd.estado_pago == "PAGADO"
    assert sol_bd.estado == "LIQUIDADO"

    # Ahora SÍ aparece en la Hoja de Beneficios / Cartola del socio como Pagado
    lista_socio_despues = await get_solicitudes(
        modo="socio", user=socio_habilitado, db=db_session
    )
    assert any(s.nomina_masiva_id == nomina.id and s.estado == "LIQUIDADO" for s in lista_socio_despues)
    movs_despues = await get_movimientos_compat(modo="socio", user=socio_habilitado, db=db_session)
    assert len(movs_despues) == 1
    assert movs_despues[0]["estado"] == "Pagado"

    # Ya no figura en nóminas pendientes en Finanzas
    assert len(await ConciliacionService.listar_nominas_masivas_pendientes(db_session)) == 0


@pytest.mark.asyncio
async def test_bono_invierno_cruce_individual_cartola_y_reversion_pruebas(
    db_session: AsyncSession,
    socio_habilitado: User,
    usuario_admin: User,
    param_grado_15: ParametroSistema,
) -> None:
    """Valida Bono de Invierno (15%), conciliación por línea individual (RUN) y reversión temporal de pruebas."""
    socio2 = User(
        rut="18.222.333-1",
        email="s2.invierno@mperalillo.cl",
        nombre_completo="Segundo Socio Habilitado",
        hashed_password="hash_test_invierno",
        rol=UserRole.SOCIO,
        is_active=True,
        departamento="Obras",
        meses_antiguedad=10,
        antiguedad="10 Meses",
    )
    db_session.add(socio2)
    await db_session.commit()

    sim = await BeneficiosService.simular_nomina_masiva(
        db_session,
        SimularNominaRequest(tipo_bono="invierno", periodo="Julio 2026"),
    )
    assert sim.total_socios_beneficiados == 3
    assert sim.monto_unitario == 112500
    assert sim.monto_total_requerido == 337500

    nomina = await BeneficiosService.ejecutar_nomina_masiva(
        db_session,
        usuario_admin,
        EjecutarNominaRequest(
            tipo_bono="invierno",
            titulo=sim.titulo,
            periodo="Julio 2026",
            porcentaje=15.0,
            detalles=sim.items,
        ),
    )

    # Conciliar socios 1 y 2 primero, y al directivo usuario_admin en la cartola final (por RUN + monto unitario)
    res_parcial = await ConciliacionService.conciliar_cartola_bancoestado(
        db_session,
        CartolaBancoEstadoIn(
            archivo_nombre="Cartola_Invierno_Parte1.csv",
            movimientos=[
                MovimientoCartolaIn(
                    fecha=date.today().isoformat(),
                    descripcion=f"TRF BANCO RUT {socio_habilitado.rut}",
                    numero_documento="OP-101",
                    monto_cargo=112500,
                ),
                MovimientoCartolaIn(
                    fecha=date.today().isoformat(),
                    descripcion=f"TRF BANCO RUT {socio2.rut}",
                    numero_documento="OP-102",
                    monto_cargo=112500,
                ),
            ],
        ),
        usuario_admin,
    )
    assert res_parcial.sin_coincidencia == 0
    assert res_parcial.total_nominas_conciliadas == 0  # Falta usuario_admin
    await db_session.refresh(nomina)
    assert nomina.estado == "PENDIENTE_PAGO"

    res_final = await ConciliacionService.conciliar_cartola_bancoestado(
        db_session,
        CartolaBancoEstadoIn(
            archivo_nombre="Cartola_Invierno_Parte2.csv",
            movimientos=[
                MovimientoCartolaIn(
                    fecha=date.today().isoformat(),
                    descripcion=f"TRF BANCO RUT {usuario_admin.rut}",
                    numero_documento="OP-103",
                    monto_cargo=112500,
                )
            ],
        ),
        usuario_admin,
    )
    assert res_final.total_nominas_conciliadas == 1
    await db_session.refresh(nomina)
    assert nomina.estado == "PAGADA"

    # Reversión temporal de pruebas limpia todo
    rev = await BeneficiosService.anular_nomina_masiva_pruebas(
        db_session, usuario_admin, nomina.id
    )
    assert rev["ok"] is True
    assert (await db_session.scalar(select(NominaMasiva).where(NominaMasiva.id == nomina.id))) is None
    assert (
        await db_session.scalar(
            select(SolicitudBeneficio).where(SolicitudBeneficio.nomina_masiva_id == nomina.id)
        )
    ) is None
    log_rev = await db_session.scalar(
        select(AuditLog).where(AuditLog.accion == "ANULAR_NOMINA_MASIVA_PRUEBAS")
    )
    assert log_rev is not None
