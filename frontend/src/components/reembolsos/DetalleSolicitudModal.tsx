// Modal de detalle de un reembolso médico con montos, fechas, pago registrado y colilla.
import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { Lock } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { SolicitudReembolso, TIPO_PRESTACION_LABELS } from '@/types';
import { formatCurrency, formatDate } from '@/lib/utils';
import { imprimirColillaReembolso } from '@/lib/colillaReembolso';
import { getEstadoBadge } from './TablaSolicitudes';

interface DetalleSolicitudModalProps {
  solicitud: SolicitudReembolso | null;
  onClose: () => void;
  onVerComprobante: (sol: SolicitudReembolso) => void;
  onIniciarAprobar?: (sol: SolicitudReembolso) => void;
  onIniciarRechazar?: (sol: SolicitudReembolso) => void;
  onIniciarPagar?: (sol: SolicitudReembolso) => void;
}

// Sección de resumen financiero y datos del beneficiario dentro de la ficha de solicitud.
const DetalleInfoGrid: React.FC<{ solicitud: SolicitudReembolso }> = ({ solicitud }) => {
  const prestacionLabel =
    solicitud.tipo_prestacion_label ||
    TIPO_PRESTACION_LABELS[solicitud.tipo_prestacion] ||
    solicitud.tipo_prestacion;

  return (
    <div className="mt-4 space-y-3 text-xs">
      {solicitud.socio_nombre && (
        <div className="p-3.5 rounded-xl bg-sky-50/60 border border-sky-200/70 flex flex-wrap items-center justify-between gap-2">
          <div>
            <span className="block text-xs text-slate-500 font-medium">Socio Titular</span>
            <span className="block text-sm text-slate-900 font-semibold mt-0.5">{solicitud.socio_nombre}</span>
          </div>
          {solicitud.socio_rut && (
            <span className="px-2.5 py-1 rounded-lg bg-white text-slate-700 font-medium border border-slate-200/80 tabular-nums">
              RUT {solicitud.socio_rut}
            </span>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/70">
          <span className="block text-xs text-slate-500 font-medium">Beneficiario / Paciente</span>
          <span className="block text-sm text-slate-900 font-semibold mt-0.5">{solicitud.beneficiario_nombre}</span>
          <span className="block text-xs text-slate-500 mt-0.5">{solicitud.beneficiario_parentesco}</span>
        </div>
        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/70">
          <span className="block text-xs text-slate-500 font-medium">Tipo de Prestación y Fechas</span>
          <span className="block text-sm text-slate-900 font-semibold mt-0.5">{prestacionLabel}</span>
          <span className="block text-xs text-slate-500 tabular-nums mt-0.5">
            Ingreso: {formatDate(solicitud.created_at)} • Atención: {formatDate(solicitud.fecha_atencion)} • Boleta: {formatDate(solicitud.fecha_boleta)}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2.5">
        <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/70">
          <span className="block text-xs text-slate-500 font-medium">Total Boleta</span>
          <span className="block text-sm text-slate-900 font-semibold tabular-nums mt-0.5">
            {formatCurrency(solicitud.monto_boleta)}
          </span>
        </div>
        <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/70">
          <span className="block text-xs text-slate-500 font-medium">Copago Socio</span>
          <span className="block text-sm text-slate-900 font-semibold tabular-nums mt-0.5">
            {formatCurrency(solicitud.monto_copago)}
          </span>
        </div>
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200/80">
          <span className="block text-xs text-[#166534] font-medium">A Reembolsar</span>
          <span className="block text-sm text-[#166534] font-bold tabular-nums mt-0.5">
            {formatCurrency(solicitud.monto_reembolso)}
          </span>
        </div>
      </div>
    </div>
  );
};

// Modal unificado de detalle de solicitud con visor de comprobante y acciones directivas de resolución.
export const DetalleSolicitudModal: React.FC<DetalleSolicitudModalProps> = ({
  solicitud,
  onClose,
  onVerComprobante,
  onIniciarAprobar,
  onIniciarRechazar,
  onIniciarPagar,
}) => {
  const { user } = useAuth();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  if (!solicitud || !mounted) return null;
  const badge = getEstadoBadge(solicitud.estado, {
    recepcionConforme: solicitud.recepcion_conforme,
    metodoPago: solicitud.metodo_pago,
  });
  const pasoActual =
    solicitud.estado === 'rechazado'
      ? 0
      : solicitud.estado === 'pagado'
        ? solicitud.recepcion_conforme
          ? 4
          : 3
        : solicitud.estado === 'aprobado'
          ? 2
          : 1;
  const esSolicitudPropia = Boolean(
    user &&
    (solicitud.socio_id === Number(user.id) ||
      (solicitud.socio_rut &&
        user.rut &&
        solicitud.socio_rut.replace(/[^0-9kK]/gi, '').toUpperCase() ===
        user.rut.replace(/[^0-9kK]/gi, '').toUpperCase()))
  );
  const esAuditor = user?.rol === 'auditor';
  const puedeResolver =
    solicitud.estado === 'en_revision' &&
    Boolean(onIniciarAprobar) &&
    Boolean(onIniciarRechazar) &&
    !esSolicitudPropia &&
    !esAuditor;

  return createPortal(
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center p-3 sm:p-4 bg-slate-900/60 backdrop-blur-xs animate-fade-in"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-2xl max-w-xl w-full shadow-2xl border border-slate-200/90 overflow-hidden animate-scale-in max-h-[90vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="h-1.5 w-full bg-gradient-to-r from-[#006799] via-[#78a200] via-[#cfa145] to-[#d94e28] shrink-0" />

        <div className="p-4 sm:p-6 overflow-y-auto space-y-4">
          {/* Header */}
          <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <span className="text-xs font-semibold text-[#006799] tabular-nums block">
                Expediente #{solicitud.codigo}
              </span>
              <h3 className="text-base font-bold text-slate-900 mt-0.5">
                Ficha Completa de Solicitud Médica
              </h3>
            </div>
            <div className="flex items-center gap-2">
              <span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium border ${badge.bg}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${badge.dot}`} />
                {solicitud.estado_label || solicitud.estado.replace('_', ' ')}
              </span>
              <button
                onClick={onClose}
                className="w-8 h-8 flex items-center justify-center rounded-xl text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
                aria-label="Cerrar"
              >
                ✕
              </button>
            </div>
          </div>

          <DetalleInfoGrid solicitud={solicitud} />

          {/* Línea de progreso del flujo de pago (HU-03 → HU-04 → HU-10) */}
          {solicitud.estado !== 'rechazado' && (
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/70">
              <span className="block text-[10px] font-bold uppercase tracking-wider text-slate-500 mb-2">
                Etapa del Proceso de Reembolso
              </span>
              <div className="grid grid-cols-4 gap-1.5 text-center text-[10px] font-semibold">
                {[
                  { n: 1, t: '1. En Revisión' },
                  { n: 2, t: '2. Pend. Pago' },
                  { n: 3, t: '3. Transferencia' },
                  { n: 4, t: '4. Conforme' },
                ].map((et) => (
                  <div
                    key={et.n}
                    className={`py-1.5 px-1 rounded-lg border ${pasoActual > et.n
                      ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                      : pasoActual === et.n
                        ? 'bg-[#006799] text-white border-[#006799]'
                        : 'bg-white text-slate-400 border-slate-200'
                      }`}
                  >
                    {pasoActual > et.n ? '✓ ' : ''}
                    {et.t}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Descripción / Glosa */}
          {solicitud.descripcion && (
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/70 text-xs">
              <span className="text-slate-500 font-medium block">Glosa / Observaciones de la Atención</span>
              <p className="text-slate-800 mt-1 leading-relaxed">{solicitud.descripcion}</p>
            </div>
          )}

          {/* Motivo de rechazo si aplica */}
          {solicitud.estado === 'rechazado' && solicitud.motivo_rechazo && (
            <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs">
              <span className="text-rose-700 font-semibold block">Causal de Rechazo Registrada</span>
              <p className="text-rose-900 mt-1">{solicitud.motivo_rechazo}</p>
            </div>
          )}

          {/* Comprobante Adjunto */}
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80">
            <span className="text-xs text-slate-500 font-medium block">Respaldo / Boleta Adjunta</span>
            {solicitud.comprobante_filename ? (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 mt-2">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="shrink-0 p-2 bg-sky-50 border border-sky-200/80 rounded-xl text-[#006799]">
                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                  </div>
                  <span className="text-xs text-slate-800 font-medium truncate" title={solicitud.comprobante_filename}>
                    {solicitud.comprobante_filename}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => onVerComprobante(solicitud)}
                  className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-[#006799] bg-sky-50 hover:bg-sky-100 border border-sky-200/90 rounded-xl transition-colors shrink-0"
                >
                  <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                  </svg>
                  Ver Comprobante
                </button>
              </div>
            ) : (
              <p className="text-xs text-slate-400 mt-1">Sin comprobante adjunto</p>
            )}
          </div>

          <div className="text-xs text-slate-400 tabular-nums">
            Solicitud ingresada el {formatDate(solicitud.created_at)}
          </div>

          {/* Datos de Pago / Liquidación (HU-04) */}
          {solicitud.estado === 'pagado' && (
            <div className="p-3.5 rounded-xl bg-emerald-50/80 border border-emerald-200 text-xs space-y-2">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span className="text-emerald-800 font-bold">
                  ✓ Pago Liquidado por Tesorería
                </span>
                <button
                  type="button"
                  onClick={() =>
                    imprimirColillaReembolso({
                      codigo: solicitud.codigo,
                      socioNombre: solicitud.socio_nombre || 'Socio',
                      socioRut: solicitud.socio_rut || '',
                      beneficiarioNombre: solicitud.beneficiario_nombre,
                      beneficiarioParentesco: solicitud.beneficiario_parentesco,
                      prestacionLabel:
                        solicitud.tipo_prestacion_label ||
                        TIPO_PRESTACION_LABELS[solicitud.tipo_prestacion] ||
                        solicitud.tipo_prestacion,
                      montoReembolso: solicitud.monto_reembolso,
                      metodoPago: solicitud.metodo_pago,
                      numeroDocumento: solicitud.numero_cheque_o_transferencia,
                      bancoEmisor: solicitud.banco_emisor,
                      fechaPago: solicitud.fecha_pago,
                      horaProceso: solicitud.hora_proceso,
                      recepcionConforme: solicitud.recepcion_conforme,
                      recepcionConformeAt: solicitud.recepcion_conforme_at,
                    })
                  }
                  className="px-3 py-1 rounded-lg text-[11px] font-bold text-[#006799] bg-white hover:bg-sky-50 border border-sky-200 transition cursor-pointer"
                >
                  🖨️ Imprimir Colilla Conforme
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2 text-[11px] text-emerald-950">
                <div>
                  <span className="text-emerald-700 block">Método / Documento</span>
                  <strong>
                    {solicitud.metodo_pago || 'Transferencia'} N° {solicitud.numero_cheque_o_transferencia || '—'}
                  </strong>
                </div>
                <div>
                  <span className="text-emerald-700 block">Banco / Fecha y Hora</span>
                  <strong>
                    {solicitud.banco_emisor || 'Banco'} • {solicitud.fecha_pago || '—'}{' '}
                    {solicitud.hora_proceso ? `(${solicitud.hora_proceso})` : ''}
                  </strong>
                </div>
              </div>
              {solicitud.recepcion_conforme && (
                <p className="text-[11px] font-semibold text-[#166534] pt-1 border-t border-emerald-200/70">
                  ✓ Recepción Conforme registrada por el socio el{' '}
                  {solicitud.recepcion_conforme_at
                    ? new Date(solicitud.recepcion_conforme_at).toLocaleString('es-CL')
                    : '—'}
                </p>
              )}
            </div>
          )}

          {/* Barra de Acciones y Resolución */}
          <div className="pt-3 border-t border-slate-100 flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-between gap-2.5">
            <button
              onClick={onClose}
              className="w-full sm:w-auto px-4 py-2 text-xs font-semibold text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-xl transition-colors text-center"
            >
              Cerrar
            </button>

              {
                solicitud.estado === 'aprobado' && onIniciarPagar && !esSolicitudPropia && !esAuditor && (
                  <button
                    type="button"
                    onClick={() => {
                      const target = solicitud;
                      onClose();
                      onIniciarPagar(target);
                    }}
                    className="w-full sm:w-auto px-4 py-2 text-xs font-bold text-white bg-gradient-to-r from-[#0c2b45] to-[#006799] hover:opacity-95 rounded-xl shadow-xs transition cursor-pointer text-center"
                  >
                    💳 Registrar Pago / Liquidar
                  </button>
                )
              }

            {solicitud.estado === 'aprobado' && esSolicitudPropia && Boolean(onIniciarPagar) && (
              <span className="w-full sm:w-auto inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs font-bold text-center">
                <Lock className="w-3.5 h-3.5 shrink-0" />
                <span>Solicitud Propia: Inhabilitado para registrar pago (Principio de Probidad)</span>
              </span>
            )}

            {solicitud.estado === 'en_revision' && esSolicitudPropia && Boolean(onIniciarAprobar) && (
              <span className="w-full sm:w-auto inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs font-bold text-center">
                <Lock className="w-3.5 h-3.5 shrink-0" />
                <span>Solicitud Propia: Inhabilitado para auto-aprobar (Principio de Probidad)</span>
              </span>
            )}

            {puedeResolver && (
              <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center gap-2 w-full sm:w-auto">
                <button
                  type="button"
                  onClick={() => {
                    const target = solicitud;
                    onClose();
                    onIniciarRechazar?.(target);
                  }}
                  className="w-full sm:w-auto px-4 py-2 text-xs font-semibold text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 rounded-xl transition-colors text-center"
                >
                  ✕ Rechazar Solicitud
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const target = solicitud;
                    onClose();
                    onIniciarAprobar?.(target);
                  }}
                  className="w-full sm:w-auto px-4 py-2 text-xs font-semibold text-white bg-[#166534] hover:bg-emerald-800 rounded-xl shadow-xs transition-colors text-center"
                >
                  ✓ Autorizar Reembolso
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
};
