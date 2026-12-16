"""Pruebas end-to-end para Bandeja Unificada Por Pagar, Excel (.xlsx) con SELECT desplegable,
manejo de rebotes bancarios, descargas sucesivas de solo faltantes y porcentaje configurable en Invierno.
"""
import io
from datetime import date

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.beneficios import get_solicitudes
from app.models import (
    DetalleNominaMasiva,
    EstadoReembolso,
    NominaMasiva,
    ParametroSistema,
    SolicitudBeneficio,
    SolicitudReembolso,
    TipoPrestacion,
    User,
    UserRole,
)
from app.schemas.admin import EditarUsuarioIn
from app.schemas.afiliacion import CargaMasivaRequestIn, CargaMasivaSocioIn
from app.schemas.beneficios import EjecutarNominaRequest, SimularNominaRequest
from app.services.admin_service import AdminService
from app.services.afiliacion_service import AfiliacionService
from app.services.beneficios_service import BeneficiosService
from app.services.conciliacion_service import ConciliacionService
from app.services.pagos_pendientes_service import PagosPendientesService


@pytest.mark.asyncio
async def test_flujo_unificado_por_pagar_excel_select_rebotes_y_porcentaje_invierno(
    db_session: AsyncSession,
    socio_habilitado: User,
    usuario_admin: User,
    param_grado_15: ParametroSistema,
) -> None:
    """Valida: Invierno % variable, .xlsx con DataValidation select, rebotes PAGO_PARCIAL -> segundo Excel solo faltantes -> PAGADA, datos bancarios y déficit Opción A."""
    socio_habilitado.banco_nombre = "BancoEstado"
    socio_habilitado.numero_cuenta_bancaria = "1122334455"
    socio_2 = User(
        rut="15.444.333-2",
        email="socio2@mperalillo.cl",
        nombre_completo="Carolina Vega Muñoz",
        hashed_password="hashed_dummy_password",
        rol=UserRole.SOCIO,
        is_active=True,
        departamento="Finanzas",
        antiguedad="2 Años",
        meses_antiguedad=24,
        estado_previsional="Al día",
        saldo_salud_disponible=150000,
        saldo_salud_total_anual=150000,
        cargas_registradas=0,
        banco_nombre="Banco de Chile",
        numero_cuenta_bancaria="99887766",
    )
    db_session.add(socio_2)
    await db_session.commit()
    await db_session.refresh(socio_2)

    # 1. Simular Bono de Invierno con porcentaje personalizado (10.0% de $750.000 = $75.000)
    # Incluye automáticamente a socio_habilitado, socio_2 y usuario_admin (Directiva >= 6m)
    sim = await BeneficiosService.simular_nomina_masiva(
        db_session,
        SimularNominaRequest(
            tipo_bono="invierno",
            periodo="Julio 2026",
            porcentaje=10.0,
        ),
    )
    assert sim.total_socios_beneficiados == 3
    assert sim.monto_unitario == 75000
    assert sim.monto_total_requerido == 225000
    assert sim.saldo_caja_disponible == 0
    assert sim.saldo_proyectado == -225000
    assert sim.fondos_suficientes is False
    bancos_sim = {it.banco_nombre for it in sim.items}
    assert {"BancoEstado", "Banco de Chile"}.issubset(bancos_sim)

    nomina = await BeneficiosService.ejecutar_nomina_masiva(
        db_session,
        usuario_admin,
        EjecutarNominaRequest(
            tipo_bono="invierno",
            titulo=sim.titulo,
            periodo="Julio 2026",
            porcentaje=10.0,
            decreto_marco="DEC-774/2026",
            acuerdo_directorio_acta="Acta N° 05/2026",
            confirmar_con_deficit=True,
            detalles=sim.items,
        ),
    )
    assert nomina.estado == "PENDIENTE_PAGO"

    # 2. Agregar 1 beneficio individual APROBADO y 1 reembolso médico APROBADO
    sol_ben = SolicitudBeneficio(
        socio_id=socio_habilitado.id,
        tipo_bono="nacimiento_hijo",
        titulo_bono="Bono Natalidad",
        porcentaje_base=13.3,
        sueldo_base_referencia=750000,
        monto_calculado=100000,
        estado="APROBADO",
        documento_tipo="Certificado de Nacimiento",
    )
    sol_rmb = SolicitudReembolso(
        codigo="RMB-9001",
        socio_id=socio_2.id,
        tipo_prestacion=TipoPrestacion.CONSULTA,
        descripcion="Consulta médica especialista",
        beneficiario_nombre=socio_2.nombre_completo,
        beneficiario_parentesco="Titular",
        monto_boleta=60000,
        monto_copago=60000,
        monto_reembolso=40000,
        fecha_atencion=date.today(),
        fecha_boleta=date.today(),
        estado=EstadoReembolso.APROBADO,
    )
    db_session.add_all([sol_ben, sol_rmb])
    await db_session.commit()
    await db_session.refresh(sol_ben)
    await db_session.refresh(sol_rmb)

    # 3. Verificar bandeja unificada Por Pagar (3 masivos + 1 beneficio + 1 reembolso = 5 por $365.000)
    resumen = await PagosPendientesService.listar_pagos_pendientes(db_session)
    assert resumen.total_pendientes == 5
    assert resumen.total_masivos == 3
    assert resumen.total_beneficios_ind == 1
    assert resumen.total_reembolsos == 1
    assert resumen.monto_total_por_pagar == 365000
    assert any(it.banco_socio == "Banco de Chile" and it.numero_cuenta_socio == "99887766" for it in resumen.items)

    # 4. Descargar Excel .xlsx real y verificar columnas Banco/N° Cuenta + lista desplegable SELECT en col L
    filename, xlsx_bytes = await PagosPendientesService.generar_excel_xlsx(db_session)
    assert filename.endswith(".xlsx")

    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    assert "Pagos_Por_Pagar" in wb.sheetnames
    assert "Resumen_y_Uso" in wb.sheetnames
    ws = wb["Pagos_Por_Pagar"]

    assert ws.cell(row=1, column=2).value == "Categoria_Tramite"
    assert ws.cell(row=1, column=4).value == "Detalle_Tramite"
    assert ws.cell(row=1, column=9).value == "Banco"
    assert ws.cell(row=1, column=10).value == "Numero_Cuenta"
    assert ws.cell(row=1, column=11).value == "Monto_CLP"
    assert ws.cell(row=1, column=12).value == "Estado_Pago"
    categorias_excel = {str(ws.cell(row=r, column=2).value) for r in range(2, 7)}
    assert categorias_excel == {"Nómina Masiva", "Beneficio Individual", "Reembolso Médico"}
    bancos_excel = {str(ws.cell(row=r, column=9).value) for r in range(2, 7)}
    assert "Banco de Chile" in bancos_excel

    dvs = list(ws.data_validations.dataValidation)
    assert len(dvs) == 1
    assert dvs[0].type == "list"
    assert dvs[0].formula1 == '"POR_PAGAR,PAGADO,REBOTADO"'
    assert dvs[0].showDropDown is False
    assert "L2:L6" in str(dvs[0].sqref)

    # También validar descarga filtrada solo Beneficios Individuales / Reembolsos
    fn_rmb, _ = await PagosPendientesService.generar_excel_xlsx(db_session, tipo="REEMBOLSO")
    assert "_REEMBOLSO_" in fn_rmb
    fn_ben, _ = await PagosPendientesService.generar_excel_xlsx(db_session, tipo="BENEFICIO")
    assert "_BENEFICIO_" in fn_ben

    det_rows = (
        await db_session.scalars(
            select(DetalleNominaMasiva)
            .where(DetalleNominaMasiva.nomina_id == nomina.id)
            .order_by(DetalleNominaMasiva.id.asc())
        )
    ).all()
    assert len(det_rows) == 3
    det1, det2, det3 = det_rows

    # 5. Simular edición en Excel: det1 & det3 PAGADO, det2 REBOTADO, RMB PAGADO, BEN POR_PAGAR
    id_col = 1
    estado_col = 12
    comp_col = 13
    obs_col = 14

    for r in range(2, 7):
        reg_val = str(ws.cell(row=r, column=id_col).value)
        if reg_val == f"MAS-{det1.id}":
            ws.cell(row=r, column=estado_col, value="PAGADO")
            ws.cell(row=r, column=comp_col, value="TRF-001")
        elif reg_val == f"MAS-{det2.id}":
            ws.cell(row=r, column=estado_col, value="REBOTADO")
            ws.cell(row=r, column=obs_col, value="Cuenta vista cerrada por usuario")
        elif reg_val == f"MAS-{det3.id}":
            ws.cell(row=r, column=estado_col, value="PAGADO")
            ws.cell(row=r, column=comp_col, value="TRF-003")
        elif reg_val == f"RMB-{sol_rmb.id}":
            ws.cell(row=r, column=estado_col, value="PAGADO")
            ws.cell(row=r, column=comp_col, value="TRF-RMB-99")
        elif reg_val == f"BEN-{sol_ben.id}":
            ws.cell(row=r, column=estado_col, value="POR_PAGAR")

    buf_mod = io.BytesIO()
    wb.save(buf_mod)

    res_imp1 = await PagosPendientesService.importar_excel_pagos(
        db_session,
        buf_mod.getvalue(),
        "Pagos_Parciales.xlsx",
        usuario_admin,
        referencia_general="LOTE-PRUEBA-1",
    )
    assert res_imp1.total_pagados == 3
    assert res_imp1.monto_total_pagado == 190000
    assert res_imp1.total_rebotados == 1
    assert res_imp1.total_aun_pendientes == 2
    assert res_imp1.monto_aun_pendiente == 175000
    assert nomina.codigo in res_imp1.nominas_parciales

    await db_session.refresh(nomina)
    await db_session.refresh(det1)
    await db_session.refresh(det2)
    await db_session.refresh(det3)
    await db_session.refresh(sol_rmb)
    await db_session.refresh(sol_ben)

    assert nomina.estado == "PAGO_PARCIAL"
    assert det1.estado_pago == "PAGADO"
    assert det2.estado_pago == "REBOTADO"
    assert det3.estado_pago == "PAGADO"
    assert det2.observacion_pago == "Cuenta vista cerrada por usuario"
    assert sol_rmb.estado == EstadoReembolso.PAGADO
    assert sol_ben.estado == "APROBADO"

    # Verificar resumen Apartado Masivo durante PAGO_PARCIAL (barra de avance y monto pendiente real)
    noms_pend = await ConciliacionService.listar_nominas_masivas_pendientes(db_session)
    assert len(noms_pend) == 1
    assert noms_pend[0].nomina_id == nomina.id
    assert noms_pend[0].socios_pagados == 2
    assert noms_pend[0].socios_pendientes == 1
    assert noms_pend[0].socios_rebotados == 1
    assert noms_pend[0].monto_pendiente_clp == 75000

    # Verificar que socio cuyo pago fue LIQUIDADO ya lo ve con banco y comprobante, mientras el rebotado NO lo ve aún
    sols_s1 = await get_solicitudes(modo="socio", user=socio_habilitado, db=db_session)
    sols_s2 = await get_solicitudes(modo="socio", user=socio_2, db=db_session)
    sol_det1 = await db_session.scalar(
        select(SolicitudBeneficio).where(
            SolicitudBeneficio.nomina_masiva_id == nomina.id,
            SolicitudBeneficio.socio_id == det1.socio_id,
        )
    )
    sol_det2 = await db_session.scalar(
        select(SolicitudBeneficio).where(
            SolicitudBeneficio.nomina_masiva_id == nomina.id,
            SolicitudBeneficio.socio_id == det2.socio_id,
        )
    )
    assert sol_det1 is not None and sol_det1.estado == "LIQUIDADO"
    assert sol_det1.numero_cheque == "TRF-001"
    assert bool(sol_det1.banco_emisor)
    assert sol_det2 is not None and sol_det2.estado == "APROBADO"

    lista_det1 = sols_s1 if det1.socio_id == socio_habilitado.id else sols_s2
    lista_det2 = sols_s1 if det2.socio_id == socio_habilitado.id else sols_s2
    assert any(s.id == sol_det1.id and s.estado == "LIQUIDADO" for s in lista_det1)
    assert all(s.id != sol_det2.id for s in lista_det2)

    # 6. Descargar SEGUNDO Excel: solo deben venir las 2 cuentas faltantes (MAS rebotado + BEN pendiente)
    _, xlsx_faltantes_bytes = await PagosPendientesService.generar_excel_xlsx(db_session)
    wb2 = load_workbook(io.BytesIO(xlsx_faltantes_bytes), data_only=False)
    ws2 = wb2["Pagos_Por_Pagar"]

    ids_segundo_excel = [
        str(ws2.cell(row=r, column=1).value)
        for r in range(2, 10)
        if str(ws2.cell(row=r, column=1).value or "").startswith(("MAS-", "BEN-", "RMB-"))
    ]
    assert set(ids_segundo_excel) == {f"MAS-{det2.id}", f"BEN-{sol_ben.id}"}

    # 7. Marcar ambas cuentas restantes como PAGADO (sin escribir comprobante manual -> genera TRF-MAS automático)
    for r in range(2, 4):
        ws2.cell(row=r, column=estado_col, value="PAGADO")

    buf_mod2 = io.BytesIO()
    wb2.save(buf_mod2)

    res_imp2 = await PagosPendientesService.importar_excel_pagos(
        db_session,
        buf_mod2.getvalue(),
        "Pagos_Saldo.xlsx",
        usuario_admin,
        referencia_general="",
    )
    assert res_imp2.total_pagados == 2
    assert res_imp2.total_aun_pendientes == 0
    assert res_imp2.monto_aun_pendiente == 0
    assert nomina.codigo in res_imp2.nominas_cerradas

    await db_session.refresh(nomina)
    await db_session.refresh(det2)
    await db_session.refresh(sol_ben)
    await db_session.refresh(sol_rmb)
    await db_session.refresh(sol_det2)
    assert nomina.estado == "PAGADA"
    assert det2.estado_pago == "PAGADO"
    assert bool(det2.numero_cheque)
    assert sol_det2.estado == "LIQUIDADO"
    assert sol_det2.numero_cheque == det2.numero_cheque
    assert bool(sol_det2.banco_emisor)
    assert sol_ben.estado == "LIQUIDADO"

    # Ahora el segundo socio ya ve su bono masivo como LIQUIDADO (Pagado) en su cuenta
    user_det2 = socio_habilitado if det2.socio_id == socio_habilitado.id else socio_2
    sols_det2_post = await get_solicitudes(
        modo="socio",
        user=user_det2,
        db=db_session,
    )
    assert any(s.id == sol_det2.id and s.estado == "LIQUIDADO" for s in sols_det2_post)

    # 8. Verificar listado de Pagados y Reversión de un socio marcado PAGADO por error en Excel
    liquidados = await PagosPendientesService.listar_pagos_liquidados(db_session)
    assert liquidados.total_liquidados == 5  # 3 masivos + 1 beneficio + 1 reembolso

    rev_out = await PagosPendientesService.revertir_pago_item(
        db_session,
        f"MAS-{det2.id}",
        "Error humano al revisar planilla Excel: transferencia no realizada",
        usuario_admin,
    )
    assert rev_out.estado_nuevo == "POR_PAGAR"
    assert rev_out.nomina_estado_nuevo == "PAGO_PARCIAL"

    await db_session.refresh(nomina)
    await db_session.refresh(det2)
    await db_session.refresh(sol_det2)
    assert nomina.estado == "PAGO_PARCIAL"
    assert nomina.fecha_pago_banco is None
    assert det2.estado_pago == "PENDIENTE_PAGO"
    assert sol_det2.estado == "APROBADO"

    # Al revertir el error, deja de verse como pagado en la cuenta del socio y vuelve a Por Pagar
    sols_det2_rev = await get_solicitudes(modo="socio", user=user_det2, db=db_session)
    assert all(s.id != sol_det2.id for s in sols_det2_rev)
    pend_rev = await PagosPendientesService.listar_pagos_pendientes(db_session, nomina_id=nomina.id)
    assert pend_rev.total_pendientes == 1
    assert pend_rev.items[0].id_registro == f"MAS-{det2.id}"

    # Coherencia BD: transferencia masiva pagada por Excel NO debe aparecer en Cheques en Tránsito
    cheques_transito = await ConciliacionService.listar_cheques_en_transito(db_session)
    assert all(c.solicitud_id != sol_rmb.id for c in cheques_transito)


@pytest.mark.asyncio
async def test_codigo_nomina_cambia_dinamicamente_a_2027(db_session: AsyncSession) -> None:
    """Confirma que los códigos de nóminas masivas cambian automáticamente según año/período real."""
    cod_2027 = await BeneficiosService._generar_codigo_nomina_masiva(
        db_session, "navidad", "Diciembre 2027"
    )
    assert cod_2027.startswith("MAS-NAV-2027-")


@pytest.mark.asyncio
async def test_probidad_impide_autopago_beneficio_individual_desde_excel(
    db_session: AsyncSession,
    usuario_admin: User,
) -> None:
    """Ley 19.754: un operador no puede marcar PAGADO un beneficio individual suyo subiendo Excel."""
    sol_propia = SolicitudBeneficio(
        socio_id=usuario_admin.id,
        tipo_bono="matrimonio",
        titulo_bono="Bono Matrimonio",
        porcentaje_base=20.0,
        sueldo_base_referencia=750000,
        monto_calculado=150000,
        estado="APROBADO",
        documento_tipo="Certificado Matrimonio",
    )
    db_session.add(sol_propia)
    await db_session.commit()
    await db_session.refresh(sol_propia)

    _, xlsx_bytes = await PagosPendientesService.generar_excel_xlsx(db_session, tipo="BENEFICIO")
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    ws = wb["Pagos_Por_Pagar"]
    ws.cell(row=2, column=12, value="PAGADO")
    buf = io.BytesIO()
    wb.save(buf)

    res = await PagosPendientesService.importar_excel_pagos(
        db_session,
        buf.getvalue(),
        "Autopago.xlsx",
        usuario_admin,
    )
    assert res.total_pagados == 0
    assert res.omitidos == 1
    assert res.detalles[0].resultado == "OMITIDO_PROBIDAD"

    await db_session.refresh(sol_propia)
    assert sol_propia.estado == "APROBADO"


@pytest.mark.asyncio
async def test_datos_bancarios_carga_masiva_y_edicion_admin(
    db_session: AsyncSession,
    usuario_admin: User,
) -> None:
    """Valida que carga masiva y edición en Admin persistan banco_nombre y numero_cuenta_bancaria."""
    res_masiva = await AfiliacionService.procesar_carga_masiva_socios(
        db_session,
        CargaMasivaRequestIn(
            registros=[
                CargaMasivaSocioIn(
                    rut="14.555.665-1",
                    nombreCompleto="Camila Rojas Pérez",
                    email="crojas@mperalillo.cl",
                    departamento="Obras",
                    bancoNombre="Banco BCI",
                    numeroCuentaBancaria="77889900",
                )
            ],
            enviarCorreos=False,
        ),
        evaluador=usuario_admin,
    )
    assert res_masiva["errores"] == []
    assert res_masiva["sociosCreados"] == 1
    u = await db_session.scalar(select(User).where(User.email == "crojas@mperalillo.cl"))
    assert u is not None
    assert u.banco_nombre == "Banco BCI"
    assert u.numero_cuenta_bancaria == "77889900"

    edit_res = await AdminService().editar_usuario(
        db_session,
        u.id,
        EditarUsuarioIn(
            banco_nombre="Banco Santander",
            numero_cuenta_bancaria="0001234567",
        ),
        current_user=usuario_admin,
    )
    assert any("banco" in c.lower() for c in edit_res["cambios"])
    await db_session.refresh(u)
    assert u.banco_nombre == "Banco Santander"
    assert u.numero_cuenta_bancaria == "0001234567"

