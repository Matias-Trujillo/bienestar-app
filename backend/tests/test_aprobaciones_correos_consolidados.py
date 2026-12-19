"""Pruebas automatizadas de correos transaccionales en solicitudes y resoluciones consolidadas."""
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.schemas.afiliacion import NuevaCargaIn
from app.schemas.beneficios import PostulacionBeneficioCreate, ValidarSolicitudRequest
from app.services.afiliacion_service import AfiliacionService
from app.services.beneficios_service import BeneficiosService
from app.services.email_buzon import default_buzon_store


@pytest.mark.asyncio
async def test_correos_al_solicitar_carga_y_postular_resolver_beneficio(
    db_session: AsyncSession, socio_habilitado: User, usuario_admin: User
) -> None:
    # 1. Solicitar nueva carga familiar -> debe emitir correo de recepción
    carga = await AfiliacionService.solicitar_nueva_carga(
        db_session,
        socio_habilitado,
        NuevaCargaIn(
            nombreCompleto="Matías Ejemplo Carga",
            run="18.456.789-K",
            parentesco="Hijo/a",
            certificadoNombre="cert_nac.pdf",
            certificadoTipo="Certificado de Nacimiento",
            certificadoData="data:image/png;base64,iVBORw0KGgo=",
        ),
    )
    correos_carga = [
        c for c in default_buzon_store.listar() if c.get("folio") == carga.folio and c.get("tipo") == "recepcion_carga_familiar"
    ]
    assert len(correos_carga) >= 1

    # 2. Postular a un beneficio social -> debe emitir correo de recepción
    sol_ben = await BeneficiosService.postular_beneficio(
        db_session,
        socio_habilitado,
        PostulacionBeneficioCreate(
            tipo_bono="nacimiento",
            motivo="Nacimiento de hijo",
            documento_tipo="Certificado de Nacimiento",
            documento_nombre="cert_nacimiento.pdf",
            rut_beneficiario="18.456.789-K",
        ),
    )
    folio_ben = f"BEN-{sol_ben.id:04d}"
    correos_ben_rec = [
        c for c in default_buzon_store.listar() if c.get("folio") == folio_ben and c.get("tipo") == "recepcion_beneficio"
    ]
    assert len(correos_ben_rec) >= 1
    assert "cid:bono_ilustracion" in (correos_ben_rec[0].get("cuerpoHtml") or "")

    # 3. Aprobar beneficio social -> debe emitir correo de resolución APROBADA
    await BeneficiosService.validar_o_liquidar(
        db_session,
        usuario_admin,
        sol_ben.id,
        ValidarSolicitudRequest(accion="APROBAR", observaciones="Cumple requisitos"),
    )
    correos_ben_res = [
        c
        for c in default_buzon_store.listar()
        if c.get("folio") == folio_ben
        and c.get("tipo") == "resolucion_beneficio"
        and c.get("estadoSolicitud") == "APROBADA"
    ]
    assert len(correos_ben_res) >= 1

    # 4. Liquidar (pagar) beneficio por transferencia -> correo sin cheques ni 60 días + reversión Admin
    await BeneficiosService.validar_o_liquidar(
        db_session,
        usuario_admin,
        sol_ben.id,
        ValidarSolicitudRequest(
            accion="LIQUIDAR",
            metodo_pago="Transferencia",
            numero_cheque="TRF-0099112",
            banco="BancoEstado",
        ),
    )
    correos_ben_pag = [
        c
        for c in default_buzon_store.listar()
        if c.get("folio") == folio_ben
        and c.get("tipo") == "resolucion_beneficio"
        and c.get("estadoSolicitud") == "PAGADA / FINALIZADA"
    ]
    assert len(correos_ben_pag) >= 1
    assert "transferencia bancaria" in correos_ben_pag[0]["cuerpoTexto"].lower()
    assert "cheque" not in correos_ben_pag[0]["cuerpoTexto"].lower()

    revertido = await BeneficiosService.revertir_pago(
        db_session, usuario_admin, sol_ben.id, "Rebote bancario por cuenta vista cerrada"
    )
    assert revertido.estado == "APROBADO"
    assert revertido.numero_cheque is None


@pytest.mark.asyncio
async def test_postular_beneficio_sin_documento_requerido_bloquea_422(
    db_session: AsyncSession, socio_habilitado: User
) -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await BeneficiosService.postular_beneficio(
            db_session,
            socio_habilitado,
            PostulacionBeneficioCreate(
                tipo_bono="nacimiento",
                motivo="Postulación sin archivo adjunto",
                documento_tipo="Certificado de Nacimiento",
                documento_nombre="",
            ),
        )
    assert exc.value.status_code == 422
    assert "Documentación obligatoria" in str(exc.value.detail)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tipo_bono",
    ["escolaridad", "nacimiento", "fallecimiento_familiar", "fallecimiento_afiliado"],
)
async def test_postular_beneficios_con_rut_invalido_bloquea_422(
    db_session: AsyncSession, socio_habilitado: User, tipo_bono: str
) -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await BeneficiosService.postular_beneficio(
            db_session,
            socio_habilitado,
            PostulacionBeneficioCreate(
                tipo_bono=tipo_bono,
                motivo="Prueba RUN inválido",
                documento_tipo="Certificado oficial",
                documento_nombre="respaldo.pdf",
                rut_beneficiario="12.345.678-9",  # Dígito verificador incorrecto (correcto es -5)
            ),
        )
    assert exc.value.status_code == 422
    assert "no es válido" in str(exc.value.detail)
