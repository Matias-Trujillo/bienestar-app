"""Políticas de límites anti-duplicados y frecuencia de postulaciones (SRP).

Evalúa exclusivamente reglas de control de envíos contra `postulaciones_talento_historial` en PostgreSQL:
  - Máximo 3 ofertas laborales activas distintas por RUN cada 30 días.
  - Máximo 2 envíos/actualizaciones a la misma oferta laboral por RUN cada 10 días.
  - Máximo 2 postulaciones espontáneas (sin oferta) por RUN cada 30 días.
  - Sin bloqueo restrictivo por IP compartida (solo techo anti-bot alto de 40 envíos/hora por IP).
"""
import math
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.talento import PerfilTalentoVecino, PostulacionTalentoHistorial

MAX_OFERTAS_DISTINTAS_30D = 3
VENTANA_OFERTAS_DIAS = 30

MAX_ENVIOS_MISMA_OFERTA_10D = 2
VENTANA_ACTUALIZACION_MISMA_OFERTA_DIAS = 10

MAX_ESPONTANEAS_30D = 2
VENTANA_ESPONTANEAS_DIAS = 30

MAX_ENVIOS_IP_HORA = 40


def _como_utc(dt: datetime) -> datetime:
    """Normaliza datetimes naive (SQLite tests) o aware (PostgreSQL) a UTC aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _dias_restantes_hasta(fecha_inicio: datetime, ventana_dias: int, ahora: datetime) -> int:
    desbloqueo = _como_utc(fecha_inicio) + timedelta(days=ventana_dias)
    segundos = (desbloqueo - ahora).total_seconds()
    return max(1, math.ceil(segundos / 86400))


class TalentoPoliticaLimites:
    """Validador SRP de límites por RUN y protección anti-bot en Trabaja con Nosotros."""

    @staticmethod
    async def validar_y_clasificar(
        db: AsyncSession,
        perfil_existente: Optional[PerfilTalentoVecino],
        oferta_id: Optional[int],
        ip_origen: str = "127.0.0.1",
        ahora: Optional[datetime] = None,
    ) -> str:
        """Valida los límites vigentes y retorna el `tipo_evento` correspondiente.

        Raises:
            HTTPException(429): Si el RUN (o un bot masivo por IP) excede el límite configurado.
        """
        now = _como_utc(ahora or datetime.now(timezone.utc))

        # 1. Techo anti-bot muy alto por IP (40/hora) para nunca bloquear a alguien ayudando a compañeros
        ip_limpia = (ip_origen or "").strip()
        if ip_limpia and ip_limpia not in ("127.0.0.1", "localhost", "testclient"):
            hace_1h = now - timedelta(hours=1)
            envios_ip_1h = (
                await db.scalar(
                    select(func.count(PostulacionTalentoHistorial.id)).where(
                        PostulacionTalentoHistorial.ip_origen == ip_limpia,
                        PostulacionTalentoHistorial.created_at >= hace_1h,
                    )
                )
                or 0
            )
            if envios_ip_1h >= MAX_ENVIOS_IP_HORA:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        "Se detectó un volumen inusual de postulaciones desde esta conexión. "
                        "Por seguridad, inténtalo nuevamente en unos minutos."
                    ),
                )

        # 2. Primera postulación histórica para este RUN
        if perfil_existente is None:
            return "POSTULACION_OFERTA" if oferta_id is not None else "POSTULACION_ESPONTANEA"

        hace_30d = now - timedelta(days=VENTANA_OFERTAS_DIAS)
        hace_10d = now - timedelta(days=VENTANA_ACTUALIZACION_MISMA_OFERTA_DIAS)

        recientes_30d = list(
            (
                await db.scalars(
                    select(PostulacionTalentoHistorial)
                    .where(
                        PostulacionTalentoHistorial.perfil_id == perfil_existente.id,
                        PostulacionTalentoHistorial.created_at >= hace_30d,
                    )
                    .order_by(PostulacionTalentoHistorial.created_at.asc())
                )
            ).all()
        )

        # 3. Postulación espontánea (sin oferta activa): máx. 2 cada 30 días por RUN
        if oferta_id is None:
            espontaneas_30d = [h for h in recientes_30d if h.oferta_id is None]
            if len(espontaneas_30d) >= MAX_ESPONTANEAS_30D:
                dias = _dias_restantes_hasta(espontaneas_30d[0].created_at, VENTANA_ESPONTANEAS_DIAS, now)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        f"Alcanzaste el límite de {MAX_ESPONTANEAS_30D} postulaciones espontáneas "
                        f"en {VENTANA_ESPONTANEAS_DIAS} días para tu RUN. Podrás enviar otra en {dias} día(s) "
                        f"o postular directamente a una oferta laboral activa."
                    ),
                )
            return "POSTULACION_ESPONTANEA"

        # 4. Reenvío / actualización a la MISMA oferta activa: máx. 2 envíos cada 10 días por RUN
        envios_misma_oferta_10d = [
            h
            for h in recientes_30d
            if h.oferta_id == oferta_id and _como_utc(h.created_at) >= hace_10d
        ]
        if len(envios_misma_oferta_10d) >= MAX_ENVIOS_MISMA_OFERTA_10D:
            dias = _dias_restantes_hasta(
                envios_misma_oferta_10d[0].created_at,
                VENTANA_ACTUALIZACION_MISMA_OFERTA_DIAS,
                now,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Alcanzaste el límite de {MAX_ENVIOS_MISMA_OFERTA_10D} envíos/actualizaciones "
                    f"para esta misma oferta en {VENTANA_ACTUALIZACION_MISMA_OFERTA_DIAS} días. "
                    f"Podrás volver a actualizar tu postulación en {dias} día(s)."
                ),
            )

        # 5. Postulaciones a ofertas activas DISTINTAS: máx. 3 ofertas distintas cada 30 días por RUN
        ofertas_distintas_30d = {h.oferta_id for h in recientes_30d if h.oferta_id is not None}
        if oferta_id not in ofertas_distintas_30d and len(ofertas_distintas_30d) >= MAX_OFERTAS_DISTINTAS_30D:
            primer_envio_oferta = next((h for h in recientes_30d if h.oferta_id is not None), recientes_30d[0])
            dias = _dias_restantes_hasta(primer_envio_oferta.created_at, VENTANA_OFERTAS_DIAS, now)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Alcanzaste el máximo de {MAX_OFERTAS_DISTINTAS_30D} ofertas laborales distintas "
                    f"postuladas en los últimos {VENTANA_OFERTAS_DIAS} días para tu RUN. "
                    f"Podrás postular a una nueva convocatoria en {dias} día(s)."
                ),
            )

        ya_postulo_a_esta_oferta = await db.scalar(
            select(PostulacionTalentoHistorial.id).where(
                PostulacionTalentoHistorial.perfil_id == perfil_existente.id,
                PostulacionTalentoHistorial.oferta_id == oferta_id,
            )
        )
        return "ACTUALIZACION_OFERTA" if ya_postulo_a_esta_oferta else "POSTULACION_OFERTA"
