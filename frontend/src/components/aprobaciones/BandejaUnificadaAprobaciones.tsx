'use client';

import React, { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  CreditCard,
  Gift,
  HeartPulse,
  Lock,
  Printer,
  RotateCcw,
  Search,
  UserPlus,
  Users,
  XCircle,
} from 'lucide-react';
import { fetchFromApi } from '@/lib/api';
import { imprimirColillaReembolso } from '@/lib/colillaReembolso';
import { getErrorMessage } from '@/lib/utils';
import { SolicitudReembolso } from '@/types';

export type TipoAprobacion = 'reembolso' | 'afiliacion' | 'carga' | 'beneficio';
export type FiltroCategoria = 'todas' | TipoAprobacion;

export interface SolicitudAfiliacionItem {
  folio: string;
  estado: string;
  fechaIngreso: string;
  nombreCompleto: string;
  run: string;
  grado: string;
  calidadContractual: string;
  email?: string | null;
  cargas?: { nombreCompleto: string; run: string; parentesco?: string | null }[];
  observacionesResolucion?: string | null;
}

export interface SolicitudCargaItem {
  id: number;
  folio: string;
  socioId: number;
  socioNombre: string;
  socioRut: string;
  nombreCompleto: string;
  run: string;
  parentesco?: string | null;
  certificadoTipo?: string | null;
  estado: string;
  fechaIngreso: string;
  observacionesResolucion?: string | null;
}

export interface SolicitudBeneficioItem {
  id: number;
  socio_id: number;
  socio_nombre: string;
  socio_rut: string;
  tipo_bono: string;
  titulo_bono: string;
  monto_calculado: number;
  estado: string;
  nomina_masiva_id?: number | null;
  motivo?: string | null;
  motivo_rechazo?: string | null;
  documento_tipo?: string | null;
  documento_nombre?: string | null;
  decreto_numero?: string | null;
  observaciones_admin?: string | null;
  metodo_pago?: string | null;
  numero_cheque?: string | null;
  banco_emisor?: string | null;
  fecha_liquidacion?: string | null;
  created_at: string;
}

interface FilaUnificada {
  uid: string;
  tipo: TipoAprobacion;
  folio: string;
  solicitanteNombre: string;
  solicitanteRut: string;
  detallePrincipal: string;
  detalleSecundario: string;
  montoClp: number | null;
  fechaTexto: string;
  estadoNormalizado: 'pendiente' | 'aprobada' | 'rechazada' | 'pagada';
  estadoLabel: string;
  rawReembolso?: SolicitudReembolso;
  rawAfiliacion?: SolicitudAfiliacionItem;
  rawCarga?: SolicitudCargaItem;
  rawBeneficio?: SolicitudBeneficioItem;
}

interface Props {
  token: string | null;
  userRol?: string;
  isSuperuser?: boolean;
  currentUserId?: string | number;
  currentUserRut?: string;
  categoriaActiva: FiltroCategoria;
  reembolsos: SolicitudReembolso[];
  afiliaciones: SolicitudAfiliacionItem[];
  cargas: SolicitudCargaItem[];
  beneficios: SolicitudBeneficioItem[];
  cargando: boolean;
  onRefreshTodo: () => Promise<void>;
  onNotificarOk: (msg: string) => void;
  onNotificarError: (msg: string) => void;
  onAprobarReembolso: (sol: SolicitudReembolso) => void;
  onRechazarReembolso: (sol: SolicitudReembolso) => void;
  onPagarReembolso: (sol: SolicitudReembolso) => void;
  onVerDetalleReembolso: (sol: SolicitudReembolso) => void;
}

function formatClp(monto: number): string {
  return new Intl.NumberFormat('es-CL', {
    style: 'currency',
    currency: 'CLP',
    maximumFractionDigits: 0,
  }).format(monto || 0);
}

function normalizarEstado(raw: string): 'pendiente' | 'aprobada' | 'rechazada' | 'pagada' {
  const s = (raw || '').toLowerCase().trim();
  if (s.includes('rechaz')) return 'rechazada';
  if (s.includes('pagad') || s.includes('liquidad')) return 'pagada';
  if (s.includes('aprob')) return 'aprobada';
  return 'pendiente';
}

const BADGE_TIPO: Record<
  TipoAprobacion,
  { label: string; className: string; icon: React.ReactNode }
> = {
  reembolso: {
    label: 'Reembolso Médico',
    className: 'bg-sky-50 text-[#006799] border border-sky-200',
    icon: <HeartPulse className="h-3.5 w-3.5" />,
  },
  afiliacion: {
    label: 'Creación de Cuenta',
    className: 'bg-indigo-50 text-indigo-700 border border-indigo-200',
    icon: <UserPlus className="h-3.5 w-3.5" />,
  },
  carga: {
    label: 'Carga Familiar',
    className: 'bg-teal-50 text-teal-700 border border-teal-200',
    icon: <Users className="h-3.5 w-3.5" />,
  },
  beneficio: {
    label: 'Beneficio Social',
    className: 'bg-amber-50 text-amber-800 border border-amber-200',
    icon: <Gift className="h-3.5 w-3.5" />,
  },
};

export function BandejaUnificadaAprobaciones({
  token,
  userRol,
  isSuperuser,
  currentUserId,
  currentUserRut,
  categoriaActiva,
  reembolsos,
  afiliaciones,
  cargas,
  beneficios,
  cargando,
  onRefreshTodo,
  onNotificarOk,
  onNotificarError,
  onAprobarReembolso,
  onRechazarReembolso,
  onPagarReembolso,
  onVerDetalleReembolso,
}: Props) {
  const rolUpper = String(userRol || '').toUpperCase();
  const puedeRevertirPago =
    Boolean(isSuperuser) ||
    rolUpper === 'ADMIN' ||
    rolUpper === 'SUPERUSUARIO' ||
    rolUpper === 'PRESIDENTE';

  // Principio de Probidad (Ley N° 19.754): identifica si una fila pertenece al usuario autenticado
  // comparando tanto el ID de usuario como el RUN normalizado para bloquear cualquier auto-autorización.
  const rutActualNorm = (currentUserRut || '').replace(/[^0-9kK]/g, '').toUpperCase();
  const idActualNum =
    currentUserId !== undefined && currentUserId !== null && String(currentUserId).trim() !== ''
      ? Number(currentUserId)
      : NaN;

  const esSolicitudPropia = (fila: FilaUnificada): boolean => {
    const rutFilaNorm = (fila.solicitanteRut || '').replace(/[^0-9kK]/g, '').toUpperCase();
    if (rutActualNorm && rutFilaNorm && rutActualNorm === rutFilaNorm) {
      return true;
    }
    if (!Number.isNaN(idActualNum)) {
      if (fila.rawReembolso?.socio_id === idActualNum) return true;
      if (fila.rawBeneficio?.socio_id === idActualNum) return true;
      if (fila.rawCarga?.socioId === idActualNum) return true;
    }
    return false;
  };

  const [filtroEstado, setFiltroEstado] = useState<'pendiente' | 'todos' | 'aprobada' | 'rechazada' | 'pagada'>('pendiente');
  const [busqueda, setBusqueda] = useState('');

  // Modal moderno unificado para Afiliación / Carga / Beneficio
  const [itemModal, setItemModal] = useState<{
    fila: FilaUnificada;
    accion: 'aprobar' | 'rechazar';
  } | null>(null);
  const [fechaSesion, setFechaSesion] = useState(new Date().toISOString().slice(0, 10));
  const [numeroActa, setNumeroActa] = useState('Acta Ordinaria');
  const [observaciones, setObservaciones] = useState('');
  const [procesando, setProcesando] = useState(false);

  // Modal moderno de Pago para Beneficios Sociales (mismo flujo simple que Reembolsos)
  const [beneficioAPagar, setBeneficioAPagar] = useState<SolicitudBeneficioItem | null>(null);
  const [beneficioDetalle, setBeneficioDetalle] = useState<SolicitudBeneficioItem | null>(null);
  const [metodoPagoBen, setMetodoPagoBen] = useState<'Transferencia'>('Transferencia');
  const [numeroDocBen, setNumeroDocBen] = useState('');
  const [bancoBen, setBancoBen] = useState('Banco');
  const [fechaPagoBen, setFechaPagoBen] = useState(new Date().toISOString().slice(0, 10));
  const [horaPagoBen, setHoraPagoBen] = useState(new Date().toTimeString().slice(0, 5));

  // Modal exclusivo de Admin para Revertir Pago (Reembolso o Beneficio)
  const [filaARevertir, setFilaARevertir] = useState<FilaUnificada | null>(null);
  const [motivoReversion, setMotivoReversion] = useState('');

  // Unifica los 4 tipos de trámite (reembolsos, afiliaciones, cargas y beneficios) en un mismo arreglo tipado
  // para renderizarlos juntos en la tabla con su etiqueta de categoría y acciones correspondientes.
  const filasUnificadas: FilaUnificada[] = useMemo(() => {
    const lista: FilaUnificada[] = [];

    reembolsos.forEach((r) => {
      const est = normalizarEstado(r.estado);
      lista.push({
        uid: `rmb-${r.id}`,
        tipo: 'reembolso',
        folio: r.codigo,
        solicitanteNombre: r.socio_nombre || r.beneficiario_nombre || 'Socio',
        solicitanteRut: r.socio_rut || '',
        detallePrincipal: r.tipo_prestacion_label || r.tipo_prestacion || 'Prestación médica',
        detalleSecundario: `Beneficiario: ${r.beneficiario_nombre || 'Titular'}`,
        montoClp: r.monto_reembolso ?? null,
        fechaTexto: (r.created_at || '').slice(0, 10),
        estadoNormalizado: est,
        estadoLabel:
          est === 'pendiente'
            ? 'Por Revisar'
            : est === 'aprobada'
              ? 'Listo para Pagar'
              : est === 'pagada'
                ? 'Pagado'
                : 'Rechazado',
        rawReembolso: r,
      });
    });

    afiliaciones.forEach((a) => {
      const est = normalizarEstado(a.estado);
      lista.push({
        uid: `af-${a.folio}`,
        tipo: 'afiliacion',
        folio: a.folio,
        solicitanteNombre: a.nombreCompleto,
        solicitanteRut: a.run,
        detallePrincipal: `Incorporación Socio (${a.calidadContractual || 'Municipal'})`,
        detalleSecundario: `Grado ${a.grado || '—'} • ${a.cargas?.length || 0} carga(s) declaradas`,
        montoClp: null,
        fechaTexto: (a.fechaIngreso || '').slice(0, 10),
        estadoNormalizado: est,
        estadoLabel: a.estado,
        rawAfiliacion: a,
      });
    });

    cargas.forEach((c) => {
      const est = normalizarEstado(c.estado);
      lista.push({
        uid: `cf-${c.folio}`,
        tipo: 'carga',
        folio: c.folio,
        solicitanteNombre: c.socioNombre,
        solicitanteRut: c.socioRut,
        detallePrincipal: `Carga: ${c.nombreCompleto} (${c.parentesco || 'Familiar'})`,
        detalleSecundario: `RUN Carga: ${c.run} • ${c.certificadoTipo || 'Certificado adjunto'}`,
        montoClp: null,
        fechaTexto: (c.fechaIngreso || '').slice(0, 10),
        estadoNormalizado: est,
        estadoLabel: c.estado,
        rawCarga: c,
      });
    });

    beneficios.forEach((b) => {
      const est = normalizarEstado(b.estado);
      lista.push({
        uid: `ben-${b.id}`,
        tipo: 'beneficio',
        folio: `BEN-${String(b.id).padStart(4, '0')}`,
        solicitanteNombre: b.socio_nombre,
        solicitanteRut: b.socio_rut,
        detallePrincipal: b.titulo_bono,
        detalleSecundario: b.motivo || 'Postulación a beneficio reglamentario',
        montoClp: b.monto_calculado,
        fechaTexto: (b.created_at || '').slice(0, 10),
        estadoNormalizado: est,
        estadoLabel:
          est === 'pendiente'
            ? 'Por Revisar'
            : est === 'aprobada'
              ? 'Listo para Pagar'
              : est === 'pagada'
                ? 'Pagado'
                : 'Rechazado',
        rawBeneficio: b,
      });
    });

    return lista;
  }, [reembolsos, afiliaciones, cargas, beneficios]);

  const filasFiltradas = useMemo(() => {
    const q = busqueda.toLowerCase().trim();
    return filasUnificadas.filter((f) => {
      if (categoriaActiva !== 'todas' && f.tipo !== categoriaActiva) return false;
      if (filtroEstado !== 'todos' && f.estadoNormalizado !== filtroEstado) return false;
      if (q) {
        return (
          f.folio.toLowerCase().includes(q) ||
          f.solicitanteNombre.toLowerCase().includes(q) ||
          f.solicitanteRut.toLowerCase().includes(q) ||
          f.detallePrincipal.toLowerCase().includes(q) ||
          BADGE_TIPO[f.tipo].label.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [filasUnificadas, categoriaActiva, filtroEstado, busqueda]);

  const abrirResolucion = (fila: FilaUnificada, accion: 'aprobar' | 'rechazar') => {
    if (esSolicitudPropia(fila)) {
      onNotificarError(
        'Por principio de probidad (Ley N° 19.754), no puedes aprobar ni rechazar tus propias solicitudes.'
      );
      return;
    }
    if (fila.tipo === 'reembolso' && fila.rawReembolso) {
      if (accion === 'aprobar') onAprobarReembolso(fila.rawReembolso);
      else onRechazarReembolso(fila.rawReembolso);
      return;
    }
    setObservaciones('');
    setFechaSesion(new Date().toISOString().slice(0, 10));
    setNumeroActa('Acta Ordinaria');
    setItemModal({ fila, accion });
  };

  const handleConfirmarResolucionUnificada = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!itemModal || !token) return;
    const { fila, accion } = itemModal;

    if (accion === 'rechazar' && observaciones.trim().length < 4) {
      onNotificarError('Debes indicar el motivo del rechazo (mínimo 4 caracteres).');
      return;
    }

    setProcesando(true);
    try {
      const headers = {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      };

      if (fila.tipo === 'afiliacion' && fila.rawAfiliacion) {
        await fetchFromApi(`/afiliacion/solicitudes/${encodeURIComponent(fila.rawAfiliacion.folio)}/resolucion`, {
          method: 'POST',
          headers,
          body: JSON.stringify({
            accion,
            fechaSesion: accion === 'aprobar' ? fechaSesion : undefined,
            numeroActa: accion === 'aprobar' ? numeroActa.trim() || 'Acta Ordinaria' : undefined,
            observaciones: observaciones.trim() || (accion === 'aprobar' ? 'Aprobada por Directorio' : ''),
          }),
        });
      } else if (fila.tipo === 'carga' && fila.rawCarga) {
        await fetchFromApi(`/afiliacion/solicitudes-cargas/${encodeURIComponent(fila.rawCarga.folio)}/resolucion`, {
          method: 'POST',
          headers,
          body: JSON.stringify({
            accion,
            fechaSesion: accion === 'aprobar' ? fechaSesion : undefined,
            numeroActa: accion === 'aprobar' ? numeroActa.trim() || 'Acta Ordinaria' : undefined,
            observaciones: observaciones.trim() || (accion === 'aprobar' ? 'Carga acreditada por Directiva' : ''),
          }),
        });
      } else if (fila.tipo === 'beneficio' && fila.rawBeneficio) {
        await fetchFromApi(`/beneficios/solicitudes/${fila.rawBeneficio.id}/validar`, {
          method: 'PATCH',
          headers,
          body: JSON.stringify({
            accion: accion === 'aprobar' ? 'APROBAR' : 'RECHAZAR',
            motivo_rechazo: accion === 'rechazar' ? observaciones.trim() : undefined,
            observaciones: observaciones.trim() || undefined,
          }),
        });
      }

      setItemModal(null);
      onNotificarOk(
        `${BADGE_TIPO[fila.tipo].label} ${fila.folio} ${accion === 'aprobar' ? 'APROBADA' : 'RECHAZADA'
        } correctamente. Se despachó notificación por correo al solicitante.`
      );
      await onRefreshTodo();
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('solicitudes-updated'));
      }
    } catch (err: unknown) {
      onNotificarError(getErrorMessage(err));
    } finally {
      setProcesando(false);
    }
  };

  // Conecta el botón "Registrar Pago" de Beneficios Sociales con PATCH /beneficios/solicitudes/{id}/validar (accion: LIQUIDAR).
  const handleConfirmarPagoBeneficio = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!beneficioAPagar || !token || numeroDocBen.trim().length < 2) {
      onNotificarError('Ingresa el número de comprobante de transferencia.');
      return;
    }
    setProcesando(true);
    try {
      await fetchFromApi(`/beneficios/solicitudes/${beneficioAPagar.id}/validar`, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          accion: 'LIQUIDAR',
          metodo_pago: metodoPagoBen,
          numero_cheque: numeroDocBen.trim(),
          banco: bancoBen.trim() || 'Banco',
          observaciones: `Pago registrado el ${fechaPagoBen} a las ${horaPagoBen}`,
        }),
      });
      setBeneficioAPagar(null);
      setNumeroDocBen('');
      onNotificarOk(
        `Beneficio BEN-${String(beneficioAPagar.id).padStart(4, '0')} marcado como PAGADO (${metodoPagoBen} N° ${numeroDocBen.trim()}). Se envió correo al socio confirmando la transferencia.`
      );
      await onRefreshTodo();
    } catch (err: unknown) {
      onNotificarError(getErrorMessage(err));
    } finally {
      setProcesando(false);
    }
  };

  // Conecta el botón "Revertir Pago" (solo Admin/Presidente/Superusuario) con los endpoints PATCH .../revertir-pago
  // para devolver una solicitud pagada a "Listos para Pagar" (por ejemplo, si un cheque caducó tras 60 días).
  const handleConfirmarReversion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!filaARevertir || !token || motivoReversion.trim().length < 5) {
      onNotificarError('Ingresa un motivo de al menos 5 caracteres para revertir el pago.');
      return;
    }
    setProcesando(true);
    try {
      const headers = {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      };
      if (filaARevertir.tipo === 'reembolso' && filaARevertir.rawReembolso) {
        await fetchFromApi(`/reembolsos/admin/solicitud/${filaARevertir.rawReembolso.id}/revertir-pago`, {
          method: 'PATCH',
          headers,
          body: JSON.stringify({ motivo: motivoReversion.trim() }),
        });
      } else if (filaARevertir.tipo === 'beneficio' && filaARevertir.rawBeneficio) {
        await fetchFromApi(`/beneficios/solicitudes/${filaARevertir.rawBeneficio.id}/revertir-pago`, {
          method: 'PATCH',
          headers,
          body: JSON.stringify({ motivo: motivoReversion.trim() }),
        });
      }
      const folioRev = filaARevertir.folio;
      setFilaARevertir(null);
      setMotivoReversion('');
      onNotificarOk(
        `Pago revertido para ${folioRev}. La solicitud volvió a "2. Listos para Pagar" y quedó registrada en auditoría.`
      );
      await onRefreshTodo();
    } catch (err: unknown) {
      onNotificarError(getErrorMessage(err));
    } finally {
      setProcesando(false);
    }
  };

  // Solo las pestañas con flujo de dinero (reembolsos, beneficios y vista global) muestran las 3 tarjetas de pago.
  // En Creación de Cuentas y Cargas Familiares se ocultan porque terminan al aprobarse o rechazarse.
  const tieneGestionPago =
    categoriaActiva !== 'afiliacion' && categoriaActiva !== 'carga';

  useEffect(() => {
    if (!tieneGestionPago && filtroEstado === 'pagada') {
      setFiltroEstado('pendiente');
    }
  }, [tieneGestionPago, filtroEstado]);

  const conteosPorPaso = useMemo(() => {
    const base = filasUnificadas.filter(
      (f) => categoriaActiva === 'todas' || f.tipo === categoriaActiva
    );
    const porRevisar = base.filter((f) => f.estadoNormalizado === 'pendiente').length;
    const listosPagarItems = base.filter((f) => f.estadoNormalizado === 'aprobada');
    const montoListosPagar = listosPagarItems.reduce((acc, f) => acc + (f.montoClp || 0), 0);
    const pagados = base.filter((f) => f.estadoNormalizado === 'pagada').length;
    const rechazados = base.filter((f) => f.estadoNormalizado === 'rechazada').length;
    return {
      porRevisar,
      listosPagar: listosPagarItems.length,
      montoListosPagar,
      pagados,
      rechazados,
      total: base.length,
    };
  }, [filasUnificadas, categoriaActiva]);

  return (
    <div className="card-modern overflow-hidden min-w-0">
      {/* Flujo Visual Intuitivo de 3 Pasos (solo para categorías con gestión de dinero) */}
      {tieneGestionPago && (
        <div className="p-4 sm:px-6 bg-slate-50/70 border-b border-slate-100">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <button
              type="button"
              onClick={() => setFiltroEstado('pendiente')}
              className={`p-3.5 rounded-2xl border text-left transition-all cursor-pointer flex items-center justify-between gap-3 ${filtroEstado === 'pendiente'
                ? 'bg-amber-50 border-amber-400 ring-2 ring-amber-400/25 shadow-xs'
                : 'bg-white border-slate-200 hover:border-amber-300'
                }`}
            >
              <div className="flex items-center gap-3">
                <span className="h-8 w-8 rounded-full bg-amber-500 text-white text-xs font-extrabold flex items-center justify-center shrink-0">
                  1
                </span>
                <div>
                  <div className="text-xs font-bold text-slate-900">Por Revisar</div>
                  <div className="text-[11px] text-slate-500">Aprobar o rechazar solicitud</div>
                </div>
              </div>
              <span className="text-lg font-extrabold text-amber-700 tabular-nums">
                {conteosPorPaso.porRevisar}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setFiltroEstado('aprobada')}
              className={`p-3.5 rounded-2xl border text-left transition-all cursor-pointer flex items-center justify-between gap-3 ${filtroEstado === 'aprobada'
                ? 'bg-sky-50 border-[#006799] ring-2 ring-[#006799]/20 shadow-xs'
                : 'bg-white border-slate-200 hover:border-sky-300'
                }`}
            >
              <div className="flex items-center gap-3">
                <span className="h-8 w-8 rounded-full bg-[#006799] text-white text-xs font-extrabold flex items-center justify-center shrink-0">
                  2
                </span>
                <div>
                  <div className="text-xs font-bold text-slate-900">Listos para Pagar</div>
                  <div className="text-[11px] text-slate-500">
                    {conteosPorPaso.montoListosPagar > 0
                      ? `Por transferir: ${formatClp(conteosPorPaso.montoListosPagar)}`
                      : 'Registrar transferencia bancaria'}
                  </div>
                </div>
              </div>
              <span className="text-lg font-extrabold text-[#006799] tabular-nums">
                {conteosPorPaso.listosPagar}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setFiltroEstado('pagada')}
              className={`p-3.5 rounded-2xl border text-left transition-all cursor-pointer flex items-center justify-between gap-3 ${filtroEstado === 'pagada'
                ? 'bg-emerald-50 border-emerald-500 ring-2 ring-emerald-500/20 shadow-xs'
                : 'bg-white border-slate-200 hover:border-emerald-300'
                }`}
            >
              <div className="flex items-center gap-3">
                <span className="h-8 w-8 rounded-full bg-emerald-600 text-white text-xs font-extrabold flex items-center justify-center shrink-0">
                  3
                </span>
                <div>
                  <div className="text-xs font-bold text-slate-900">Pagados</div>
                  <div className="text-[11px] text-slate-500">Finalizados • Colilla lista</div>
                </div>
              </div>
              <span className="text-lg font-extrabold text-[#166534] tabular-nums">
                {conteosPorPaso.pagados}
              </span>
            </button>
          </div>
        </div>
      )}

      {/* Barra secundaria de filtros y buscador */}
      <div className="p-4 sm:px-6 border-b border-slate-100 flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(tieneGestionPago
            ? ([
              { id: 'pendiente', label: `1. Por Revisar (${conteosPorPaso.porRevisar})` },
              { id: 'aprobada', label: `2. Listos para Pagar (${conteosPorPaso.listosPagar})` },
              { id: 'pagada', label: `3. Pagados (${conteosPorPaso.pagados})` },
              { id: 'rechazada', label: `Rechazados (${conteosPorPaso.rechazados})` },
              { id: 'todos', label: `Todos (${conteosPorPaso.total})` },
            ] as const)
            : ([
              { id: 'pendiente', label: `Pendientes (${conteosPorPaso.porRevisar})` },
              { id: 'aprobada', label: `Aprobadas (${conteosPorPaso.listosPagar})` },
              { id: 'rechazada', label: `Rechazadas (${conteosPorPaso.rechazados})` },
              { id: 'todos', label: `Todas (${conteosPorPaso.total})` },
            ] as const)
          ).map((st) => (
            <button
              key={st.id}
              type="button"
              onClick={() => setFiltroEstado(st.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${filtroEstado === st.id
                ? 'bg-[#0c2b45] text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
            >
              {st.label}
            </button>
          ))}
        </div>

        <div className="relative w-full md:w-72">
          <Search className="h-3.5 w-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            placeholder="Buscar folio, RUN, socio o tipo..."
            className="w-full pl-9 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
          />
        </div>
      </div>

      {/* Tabla consolidada */}
      {cargando && filasUnificadas.length === 0 ? (
        <div className="p-10 text-center text-xs text-slate-400">
          Cargando bandeja consolidada de aprobaciones...
        </div>
      ) : filasFiltradas.length === 0 ? (
        <div className="p-10 text-center text-xs text-slate-500">
          No hay solicitudes para los filtros seleccionados.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                <th className="py-3 px-4">Tipo de Aprobación</th>
                <th className="py-3 px-4">Folio y Fecha</th>
                <th className="py-3 px-4">Solicitante</th>
                <th className="py-3 px-4">Detalle / Monto</th>
                <th className="py-3 px-4">Estado</th>
                <th className="py-3 px-4 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filasFiltradas.map((f) => {
                const badge = BADGE_TIPO[f.tipo];
                const esPropia = esSolicitudPropia(f);
                return (
                  <tr key={f.uid} className="hover:bg-slate-50/70 transition-colors">
                    <td className="py-3 px-4 align-middle whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold ${badge.className}`}
                      >
                        {badge.icon}
                        <span>{badge.label}</span>
                      </span>
                    </td>
                    <td className="py-3 px-4 align-middle tabular-nums whitespace-nowrap">
                      <div className="font-bold text-slate-900">{f.folio}</div>
                      <div className="text-[11px] text-slate-500">{f.fechaTexto}</div>
                    </td>
                    <td className="py-3 px-4 align-middle">
                      <div className="font-semibold text-slate-900">{f.solicitanteNombre}</div>
                      <div className="text-[11px] text-slate-500 tabular-nums">{f.solicitanteRut}</div>
                    </td>
                    <td className="py-3 px-4 align-middle">
                      <div className="font-medium text-slate-800">{f.detallePrincipal}</div>
                      <div className="text-[11px] text-slate-500">
                        {f.detalleSecundario}
                        {f.montoClp !== null && (
                          <span className="ml-1.5 font-bold text-[#166534] tabular-nums">
                            • {formatClp(f.montoClp)}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="py-3 px-4 align-middle whitespace-nowrap">
                      <span
                        className={`inline-block px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${f.estadoNormalizado === 'pendiente'
                          ? 'bg-amber-50 text-amber-800 border border-amber-200'
                          : f.estadoNormalizado === 'aprobada'
                            ? 'bg-emerald-50 text-[#166534] border border-emerald-200'
                            : f.estadoNormalizado === 'pagada'
                              ? 'bg-sky-50 text-[#006799] border border-sky-200'
                              : 'bg-rose-50 text-rose-700 border border-rose-200'
                          }`}
                      >
                        {f.estadoLabel}
                      </span>
                    </td>
                    <td className="py-3 px-4 align-middle text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        {f.tipo === 'reembolso' && f.rawReembolso && (
                          <button
                            type="button"
                            onClick={() => onVerDetalleReembolso(f.rawReembolso!)}
                            className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                          >
                            Ver
                          </button>
                        )}
                        {f.tipo === 'beneficio' && f.rawBeneficio && (
                          <button
                            type="button"
                            onClick={() => setBeneficioDetalle(f.rawBeneficio!)}
                            className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                          >
                            Ver
                          </button>
                        )}
                          { esPropia &&
                          (f.estadoNormalizado === 'pendiente' ||
                            f.estadoNormalizado === 'aprobada') && (
                            <span
                              className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-500 border border-slate-200 font-semibold inline-flex items-center gap-1.5 cursor-not-allowed select-none"
                              title="Principio de Probidad (Ley N° 19.754): No puedes aprobar, rechazar ni autorizar pagos de tus propias solicitudes. Debe resolverla otro integrante habilitado."
                            >
                              <Lock className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                              <span>Solicitud propia</span>
                            </span>
                          )}
                        {!esPropia && f.estadoNormalizado === 'pendiente' && (
                          <>
                            <button
                              type="button"
                              onClick={() => abrirResolucion(f, 'aprobar')}
                              className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold cursor-pointer inline-flex items-center gap-1"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              <span>Aprobar</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => abrirResolucion(f, 'rechazar')}
                              className="px-2.5 py-1 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 font-semibold cursor-pointer inline-flex items-center gap-1"
                            >
                              <XCircle className="h-3.5 w-3.5" />
                              <span>Rechazar</span>
                            </button>
                          </>
                        )}
                          {!esPropia &&
                        f.tipo === 'reembolso' &&
                        f.estadoNormalizado === 'aprobada' &&
                        f.rawReembolso && (
                        <button
                          type="button"
                          onClick={() => onPagarReembolso(f.rawReembolso!)}
                          className="px-2.5 py-1 rounded-lg bg-[#006799] hover:bg-[#0c2b45] text-white font-semibold cursor-pointer inline-flex items-center gap-1"
                        >
                          <CreditCard className="h-3.5 w-3.5" />
                          <span>Registrar Pago</span>
                        </button>
                          )}
                          {!esPropia &&
                        f.tipo === 'beneficio' &&
                        f.estadoNormalizado === 'aprobada' &&
                        f.rawBeneficio && (
                        <button
                          type="button"
                          onClick={() => {
                            setBeneficioAPagar(f.rawBeneficio!);
                            setMetodoPagoBen('Transferencia');
                            setNumeroDocBen('');
                            setBancoBen('Banco');
                            setFechaPagoBen(new Date().toISOString().slice(0, 10));
                            setHoraPagoBen(new Date().toTimeString().slice(0, 5));
                          }}
                          className="px-2.5 py-1 rounded-lg bg-[#006799] hover:bg-[#0c2b45] text-white font-semibold cursor-pointer inline-flex items-center gap-1"
                        >
                          <CreditCard className="h-3.5 w-3.5" />
                          <span>Registrar Pago</span>
                        </button>
                          )}
                        {f.tipo === 'beneficio' &&
                          f.estadoNormalizado === 'pagada' &&
                          f.rawBeneficio && (
                            <button
                              type="button"
                              onClick={() => {
                                const b = f.rawBeneficio!;
                                imprimirColillaReembolso({
                                  codigo: `BEN-${String(b.id).padStart(4, '0')}`,
                                  socioNombre: b.socio_nombre || 'Socio',
                                  socioRut: b.socio_rut || '',
                                  beneficiarioNombre: b.socio_nombre || 'Titular',
                                  beneficiarioParentesco: 'Titular',
                                  prestacionLabel: `Beneficio Social • ${b.titulo_bono}`,
                                  montoReembolso: b.monto_calculado || 0,
                                  metodoPago: b.metodo_pago || 'Transferencia',
                                  numeroDocumento: b.numero_cheque || '',
                                  bancoEmisor: b.banco_emisor || 'Banco',
                                  fechaPago: (b.fecha_liquidacion || '').slice(0, 10),
                                  horaProceso: (b.fecha_liquidacion || '').slice(11, 16),
                                  recepcionConforme: false,
                                  recepcionConformeAt: null,
                                });
                              }}
                              className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer inline-flex items-center gap-1"
                            >
                              <Printer className="h-3.5 w-3.5" />
                              <span>Colilla</span>
                            </button>
                          )}
                        {f.tipo === 'reembolso' &&
                          f.estadoNormalizado === 'pagada' &&
                          f.rawReembolso && (
                            <button
                              type="button"
                              onClick={() => {
                                const r = f.rawReembolso!;
                                imprimirColillaReembolso({
                                  codigo: r.codigo,
                                  socioNombre: r.socio_nombre || r.beneficiario_nombre || '',
                                  socioRut: r.socio_rut || r.beneficiario_run || '',
                                  beneficiarioNombre: r.beneficiario_nombre,
                                  beneficiarioParentesco: r.beneficiario_parentesco,
                                  prestacionLabel: r.tipo_prestacion_label,
                                  montoReembolso: r.monto_reembolso || r.monto_copago,
                                  metodoPago: r.metodo_pago,
                                  numeroDocumento: r.numero_cheque_o_transferencia,
                                  bancoEmisor: r.banco_emisor,
                                  fechaPago: r.fecha_pago,
                                  horaProceso: r.hora_proceso,
                                  recepcionConforme: r.recepcion_conforme,
                                  recepcionConformeAt: r.recepcion_conforme_at,
                                });
                              }}
                              className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer inline-flex items-center gap-1"
                            >
                              <Printer className="h-3.5 w-3.5" />
                              <span>Colilla</span>
                            </button>
                          )}
                          {!esPropia &&
                        puedeRevertirPago &&
                        f.estadoNormalizado === 'pagada' &&
                        (f.tipo === 'reembolso' || f.tipo === 'beneficio') && (
                        <button
                          type="button"
                          onClick={() => {
                            setFilaARevertir(f);
                            setMotivoReversion('');
                          }}
                          className="px-2.5 py-1 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-semibold cursor-pointer inline-flex items-center gap-1"
                          title="Solo Admin/Presidente: devolver a Listo para Pagar (ej. rebote o corrección)"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                          <span>Revertir Pago</span>
                        </button>
                          )}
                        {esPropia &&
                          puedeRevertirPago &&
                          f.estadoNormalizado === 'pagada' &&
                          (f.tipo === 'reembolso' || f.tipo === 'beneficio') && (
                            <span
                              className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-500 border border-slate-200 font-semibold inline-flex items-center gap-1.5 cursor-not-allowed select-none"
                              title="Principio de Probidad (Ley N° 19.754): No puedes revertir el pago de una solicitud propia."
                            >
                              <Lock className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                              <span>Solicitud propia</span>
                            </span>
                          )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Modal Moderno de Resolución (Afiliación / Carga / Beneficio) */}
      {itemModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div
              className={`px-6 py-4 text-white flex items-center justify-between ${itemModal.accion === 'aprobar'
                ? 'bg-gradient-to-r from-[#166534] to-emerald-600'
                : 'bg-gradient-to-r from-rose-700 to-rose-600'
                }`}
            >
              <div>
                <h3 className="text-sm font-bold">
                  {itemModal.accion === 'aprobar' ? 'Aprobar' : 'Rechazar'}{' '}
                  {BADGE_TIPO[itemModal.fila.tipo].label}
                </h3>
                <p className="text-[11px] text-white/85 mt-0.5">
                  Folio {itemModal.fila.folio} • {itemModal.fila.solicitanteNombre}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setItemModal(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>

            <form onSubmit={handleConfirmarResolucionUnificada} className="p-6 space-y-4 text-xs">
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
                <div className="font-semibold text-slate-900">{itemModal.fila.detallePrincipal}</div>
                <div className="text-slate-500">{itemModal.fila.detalleSecundario}</div>
              </div>

              {itemModal.accion === 'aprobar' &&
                (itemModal.fila.tipo === 'afiliacion' || itemModal.fila.tipo === 'carga') && (
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">
                        Fecha Sesión Directorio
                      </label>
                      <input
                        type="date"
                        required
                        value={fechaSesion}
                        onChange={(e) => setFechaSesion(e.target.value)}
                        className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-700 mb-1">N° de Acta</label>
                      <input
                        type="text"
                        required
                        value={numeroActa}
                        onChange={(e) => setNumeroActa(e.target.value)}
                        className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                      />
                    </div>
                  </div>
                )}

              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  {itemModal.accion === 'rechazar'
                    ? 'Motivo del rechazo (obligatorio)'
                    : 'Observaciones (opcional)'}
                </label>
                <textarea
                  rows={3}
                  required={itemModal.accion === 'rechazar'}
                  placeholder={
                    itemModal.accion === 'rechazar'
                      ? 'Indica claramente el motivo del rechazo para notificar al socio...'
                      : 'Observaciones de aprobación...'
                  }
                  value={observaciones}
                  onChange={(e) => setObservaciones(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                />
              </div>

              <div className="p-3 rounded-xl bg-sky-50 border border-sky-200/80 text-[11px] text-[#006799]">
                Al confirmar, el sistema actualizará el estado y <strong>enviará automáticamente un correo electrónico</strong> al solicitante con el resultado.
              </div>

              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  disabled={procesando}
                  onClick={() => setItemModal(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className={`px-4 py-2 rounded-xl text-white font-semibold cursor-pointer disabled:opacity-50 ${itemModal.accion === 'aprobar'
                    ? 'bg-emerald-600 hover:bg-emerald-700'
                    : 'bg-rose-600 hover:bg-rose-700'
                    }`}
                >
                  {procesando
                    ? 'Procesando...'
                    : itemModal.accion === 'aprobar'
                      ? 'Confirmar Aprobación y Notificar'
                      : 'Confirmar Rechazo y Notificar'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Simple de Registro de Pago para Beneficio Social */}
      {beneficioAPagar && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Registrar Pago — Beneficio Social</h3>
                <p className="text-[11px] text-sky-100 mt-0.5">
                  BEN-{String(beneficioAPagar.id).padStart(4, '0')} • {beneficioAPagar.socio_nombre} ({formatClp(beneficioAPagar.monto_calculado)})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setBeneficioAPagar(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <form onSubmit={handleConfirmarPagoBeneficio} className="p-6 space-y-4 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Medio de Pago</label>
                <div className="px-3 py-2 rounded-xl border bg-sky-50 border-[#006799] text-[#006799] font-semibold">
                  Transferencia Bancaria
                </div>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  N° de Comprobante de Transferencia
                </label>
                <input
                  type="text"
                  required
                  placeholder="Ej: TRF-202611-889"
                  value={numeroDocBen}
                  onChange={(e) => setNumeroDocBen(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Banco Emisor</label>
                <input
                  type="text"
                  value={bancoBen}
                  onChange={(e) => setBancoBen(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Fecha de Pago</label>
                  <input
                    type="date"
                    required
                    value={fechaPagoBen}
                    onChange={(e) => setFechaPagoBen(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799] tabular-nums"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Hora Proceso</label>
                  <input
                    type="time"
                    required
                    value={horaPagoBen}
                    onChange={(e) => setHoraPagoBen(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799] tabular-nums"
                  />
                </div>
              </div>
              <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-[11px] text-[#166534]">
                Al confirmar, quedará en estado <strong>Pagado</strong> y se enviará correo automático al socio confirmando la transferencia bancaria.
              </div>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setBeneficioAPagar(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {procesando ? 'Registrando...' : 'Confirmar Pago y Notificar'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Exclusivo de Admin para Revertir Pago (Rebote / Corrección) */}
      {filaARevertir && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-amber-600 to-amber-500 text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Revertir Pago (Solo Administración)</h3>
                <p className="text-[11px] text-amber-100 mt-0.5">
                  Folio {filaARevertir.folio} • {filaARevertir.solicitanteNombre}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setFilaARevertir(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <form onSubmit={handleConfirmarReversion} className="p-6 space-y-4 text-xs">
              <p className="text-slate-600 leading-relaxed">
                Esta acción anulará el pago actual y devolverá la solicitud a <strong>“2. Listos para Pagar”</strong> para que Tesorería pueda registrar una nueva transferencia.
              </p>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Motivo de la reversión (obligatorio)
                </label>
                <textarea
                  rows={3}
                  required
                  placeholder="Ej: Transferencia rebotada por cuenta cerrada; se corregirá comprobante."
                  value={motivoReversion}
                  onChange={(e) => setMotivoReversion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-amber-500"
                />
              </div>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setFilaARevertir(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {procesando ? 'Revirtiendo...' : 'Sí, Revertir a Listo para Pagar'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal de Detalle de Beneficio Social (mismo estándar que Reembolsos Médicos) */}
      {beneficioDetalle && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">
                  Detalle de Beneficio Social • BEN-{String(beneficioDetalle.id).padStart(4, '0')}
                </h3>
                <p className="text-[11px] text-sky-100 mt-0.5">{beneficioDetalle.titulo_bono}</p>
              </div>
              <button
                type="button"
                onClick={() => setBeneficioDetalle(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <div className="p-6 space-y-3 text-xs">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                <div className="flex justify-between gap-2">
                  <span className="text-slate-500">Solicitante</span>
                  <span className="font-bold text-slate-900">{beneficioDetalle.socio_nombre}</span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-slate-500">RUT</span>
                  <span className="font-semibold text-slate-700 tabular-nums">{beneficioDetalle.socio_rut}</span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-slate-500">Monto Beneficio</span>
                  <span className="font-extrabold text-[#166534] tabular-nums">
                    {formatClp(beneficioDetalle.monto_calculado)}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-slate-500">Documento / Respaldo</span>
                  <span className="font-medium text-slate-800">
                    {beneficioDetalle.documento_tipo || beneficioDetalle.documento_nombre || 'Adjunto'}
                  </span>
                </div>
                {beneficioDetalle.decreto_numero && (
                  <div className="flex justify-between gap-2">
                    <span className="text-slate-500">N° Decreto</span>
                    <span className="font-semibold text-slate-800">{beneficioDetalle.decreto_numero}</span>
                  </div>
                )}
                {beneficioDetalle.motivo && (
                  <div className="pt-2 border-t border-slate-200">
                    <span className="text-slate-500 block mb-0.5">Motivo / Detalle</span>
                    <span className="text-slate-800">{beneficioDetalle.motivo}</span>
                  </div>
                )}
              </div>

              {normalizarEstado(beneficioDetalle.estado) === 'pagada' && (
                <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 space-y-1.5">
                  <div className="font-bold text-[#166534]">Respaldo de Pago Registrado</div>
                  <div className="flex justify-between text-slate-700">
                    <span>Medio / Documento:</span>
                    <span className="font-semibold">
                      {beneficioDetalle.metodo_pago || 'Transferencia'} N° {beneficioDetalle.numero_cheque || '—'}
                    </span>
                  </div>
                  <div className="flex justify-between text-slate-700">
                    <span>Banco / Fecha:</span>
                    <span className="font-semibold tabular-nums">
                      {beneficioDetalle.banco_emisor || 'Banco'} • {beneficioDetalle.fecha_liquidacion || '—'}
                    </span>
                  </div>
                </div>
              )}

              <div className="pt-2 flex justify-end border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setBeneficioDetalle(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cerrar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
