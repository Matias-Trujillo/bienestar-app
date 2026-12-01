'use client';

import React, { useEffect, useState } from 'react';
import { CheckCircle2, Clock, FileSpreadsheet, ShieldAlert, X } from 'lucide-react';
import { fetchFromApi } from '@/lib/api';
import { formatClp } from './types';

export interface HistorialAporteSocioItem {
  id: number;
  conciliacion_id: number;
  conciliacion_codigo: string;
  periodo: string;
  sueldo_base_registrado: number;
  sueldo_base_estimado_rrhh?: number | null;
  monto_esperado: number;
  monto_descontado_cod47: number;
  diferencia: number;
  estado: string;
  cambio_detectado: boolean;
  antiguedad_aplicada: boolean;
  motivo_brecha: string;
  regularizado_por_nombre?: string | null;
  fecha_registro: string;
}

export interface HistorialAporteSocioData {
  socio_id: number;
  socio_nombre: string;
  socio_rut: string;
  grado: string;
  sueldo_base_clp: number;
  cuota_4pct_esperada: number;
  meses_antiguedad: number;
  antiguedad_texto: string;
  meses_carencia_requeridos: number;
  habilitado_beneficios: boolean;
  estado_previsional: string;
  cuotas_al_dia_count: number;
  cuotas_con_brecha_count: number;
  total_aportado_clp: number;
  historial: HistorialAporteSocioItem[];
}

function renderEstadoBadge(estado: string) {
  if (estado === 'AL_DIA') {
    return (
      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-[#166534] border border-emerald-200">
        Al día
      </span>
    );
  }
  if (estado === 'VARIACION_SUELDO') {
    return (
      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-sky-50 text-[#006799] border border-sky-200">
        Variación salarial
      </span>
    );
  }
  if (estado === 'REGULARIZADO') {
    return (
      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-teal-50 text-teal-800 border border-teal-200">
        Regularizado
      </span>
    );
  }
  return (
    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-rose-50 text-rose-700 border border-rose-200">
      Con brecha
    </span>
  );
}

interface ModalProps {
  socioId: number | null;
  token: string | null;
  onClose: () => void;
}

/** Modal administrativo para consultar la cartola mensual del 4% de cualquier socio. */
export function HistorialCuotas4PctModal({ socioId, token, onClose }: ModalProps) {
  const [data, setData] = useState<HistorialAporteSocioData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!socioId || !token) return;
    let cancelado = false;
    setLoading(true);
    setError(null);
    fetchFromApi<HistorialAporteSocioData>(`/finanzas/socios/${socioId}/historial-4pct`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => {
        if (!cancelado) setData(res);
      })
      .catch((err) => {
        if (!cancelado) setError(err instanceof Error ? err.message : 'No se pudo cargar el historial.');
      })
      .finally(() => {
        if (!cancelado) setLoading(false);
      });
    return () => {
      cancelado = true;
    };
  }, [socioId, token]);

  if (!socioId) return null;

  const pctCarencia = data
    ? Math.min(100, Math.round((data.meses_antiguedad / Math.max(1, data.meses_carencia_requeridos)) * 100))
    : 0;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-3xl max-h-[88vh] flex flex-col overflow-hidden animate-fade-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-6 py-4 bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white flex items-center justify-between gap-3 shrink-0">
          <div>
            <span className="text-[10px] font-bold uppercase tracking-wider text-sky-200 block">
              Cartola Individual de Cotizaciones 4% (Código 47)
            </span>
            <h3 className="text-sm sm:text-base font-bold mt-0.5">
              {data ? `${data.socio_nombre} (${data.socio_rut})` : 'Cargando historial del socio...'}
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-white cursor-pointer"
            aria-label="Cerrar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 sm:p-6 overflow-y-auto space-y-5 text-xs">
          {loading ? (
            <div className="py-10 text-center text-slate-400">Consultando cotizaciones 4% en PostgreSQL...</div>
          ) : error ? (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 font-semibold">
              ⚠ {error}
            </div>
          ) : data ? (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                  <span className="text-[11px] text-slate-500 block">Sueldo Base / Grado</span>
                  <span className="text-sm font-extrabold text-slate-900 tabular-nums block mt-0.5">
                    {formatClp(data.sueldo_base_clp)}
                  </span>
                  <span className="text-[10px] text-slate-500">{data.grado}</span>
                </div>
                <div className="p-3 rounded-xl bg-sky-50/70 border border-sky-200/70">
                  <span className="text-[11px] text-[#006799] block">Cuota 4% Esperada</span>
                  <span className="text-sm font-extrabold text-[#0c2b45] tabular-nums block mt-0.5">
                    {formatClp(data.cuota_4pct_esperada)}
                  </span>
                  <span className="text-[10px] text-slate-500">Mensual Cód. 47</span>
                </div>
                <div className="p-3 rounded-xl bg-emerald-50/70 border border-emerald-200/70">
                  <span className="text-[11px] text-[#166534] block">Antigüedad / Estado</span>
                  <span className="text-sm font-extrabold text-[#166534] tabular-nums block mt-0.5">
                    {data.meses_antiguedad} {data.meses_antiguedad === 1 ? 'mes' : 'meses'}
                  </span>
                  <span className="text-[10px] font-semibold text-slate-600">{data.estado_previsional}</span>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                  <span className="text-[11px] text-slate-500 block">Total Aportado (4%)</span>
                  <span className="text-sm font-extrabold text-slate-900 tabular-nums block mt-0.5">
                    {formatClp(data.total_aportado_clp)}
                  </span>
                  <span className="text-[10px] text-slate-500">
                    {data.cuotas_al_dia_count} al día • {data.cuotas_con_brecha_count} brecha(s)
                  </span>
                </div>
              </div>

              {/* Progreso de Carencia 6 meses */}
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-800 flex items-center gap-1.5">
                    {data.habilitado_beneficios ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    ) : (
                      <Clock className="h-4 w-4 text-amber-600" />
                    )}
                    <span>
                      {data.habilitado_beneficios
                        ? 'Socio Habilitado (Carencia de 6 meses cumplida)'
                        : `Período de Carencia: ${data.meses_antiguedad} de ${data.meses_carencia_requeridos} meses cotizados`}
                    </span>
                  </span>
                  <span className="font-mono font-bold text-[#006799] tabular-nums">{pctCarencia}%</span>
                </div>
                <div className="h-2 w-full rounded-full bg-slate-200 overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${
                      data.habilitado_beneficios ? 'bg-emerald-600' : 'bg-amber-500'
                    }`}
                    style={{ width: `${pctCarencia}%` }}
                  />
                </div>
              </div>

              {data.historial.length === 0 ? (
                <div className="p-8 text-center rounded-xl border border-dashed border-slate-200 text-slate-500">
                  Este socio aún no registra cotizaciones conciliadas en planillas mensuales Código 47.
                </div>
              ) : (
                <div className="overflow-x-auto border border-slate-200/80 rounded-xl">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="bg-slate-50 border-b border-slate-200/80 text-slate-600 font-semibold">
                        <th className="py-2.5 px-3">Período / Folio</th>
                        <th className="py-2.5 px-3 text-right">Esperado 4%</th>
                        <th className="py-2.5 px-3 text-right">Descontado RRHH</th>
                        <th className="py-2.5 px-3">Estado</th>
                        <th className="py-2.5 px-3">Detalle / Variación</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.historial.map((h) => (
                        <tr key={h.id} className="hover:bg-slate-50/70">
                          <td className="py-2.5 px-3 tabular-nums">
                            <div className="font-bold text-slate-900">{h.periodo}</div>
                            <div className="text-[10px] text-slate-500 font-mono">{h.conciliacion_codigo}</div>
                          </td>
                          <td className="py-2.5 px-3 text-right tabular-nums text-slate-700">
                            {formatClp(h.monto_esperado)}
                          </td>
                          <td className="py-2.5 px-3 text-right tabular-nums font-bold text-slate-900">
                            {formatClp(h.monto_descontado_cod47)}
                          </td>
                          <td className="py-2.5 px-3 space-y-1">
                            <div>{renderEstadoBadge(h.estado)}</div>
                            {h.antiguedad_aplicada && (
                              <span className="block text-[10px] font-semibold text-emerald-700">
                                +1 mes acreditado
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 text-[11px] text-slate-600">
                            {h.motivo_brecha || 'Cuota descontada conforme a sueldo base.'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/** Tarjeta compacta en la Hoja del Socio para consultar su propia cartola del 4% y carencia. */
export function MiCartola4PctCard({ token }: { token: string | null }) {
  const [data, setData] = useState<HistorialAporteSocioData | null>(null);
  const [abierto, setAbierto] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelado = false;
    fetchFromApi<HistorialAporteSocioData>('/finanzas/mi-historial-4pct', {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => {
        if (!cancelado) setData(res);
      })
      .catch(() => {
        // silencioso
      });
    return () => {
      cancelado = true;
    };
  }, [token]);

  if (!data) return null;

  const pctCarencia = Math.min(
    100,
    Math.round((data.meses_antiguedad / Math.max(1, data.meses_carencia_requeridos)) * 100)
  );
  const tieneBrecha = data.estado_previsional.toLowerCase().includes('brecha');

  return (
    <div className="card-modern p-5 space-y-3.5 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-xl bg-sky-50 border border-sky-200/80 text-[#006799] flex items-center justify-center shrink-0">
            <FileSpreadsheet className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Mis Cotizaciones Mensuales (4% Código 47) y Carencia
            </h3>
            <p className="text-xs text-slate-500">
              Cuota estimada: <strong className="text-slate-700">{formatClp(data.cuota_4pct_esperada)}</strong> (4% de {formatClp(data.sueldo_base_clp)}) •{' '}
              {data.cuotas_al_dia_count} cuota(s) conciliada(s)
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`px-2.5 py-1 rounded-full text-[11px] font-bold inline-flex items-center gap-1 border ${
              tieneBrecha
                ? 'bg-rose-50 text-rose-700 border-rose-200'
                : data.habilitado_beneficios
                  ? 'bg-emerald-50 text-[#166534] border-emerald-200'
                  : 'bg-amber-50 text-amber-800 border-amber-200'
            }`}
          >
            {tieneBrecha ? (
              <ShieldAlert className="h-3.5 w-3.5" />
            ) : data.habilitado_beneficios ? (
              <CheckCircle2 className="h-3.5 w-3.5" />
            ) : (
              <Clock className="h-3.5 w-3.5" />
            )}
            <span>
              {tieneBrecha
                ? 'Con brecha pendiente'
                : data.habilitado_beneficios
                  ? 'Habilitado y Al día'
                  : `Carencia: ${data.meses_antiguedad}/${data.meses_carencia_requeridos} meses`}
            </span>
          </span>
          {data.historial.length > 0 && (
            <button
              type="button"
              onClick={() => setAbierto((v) => !v)}
              className="px-3 py-1 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 cursor-pointer"
            >
              {abierto ? 'Ocultar cartola' : `Ver cartola (${data.historial.length})`}
            </button>
          )}
        </div>
      </div>

      {!data.habilitado_beneficios && (
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[11px] text-slate-600">
            <span>Progreso de carencia reglamentaria (Ley N° 19.754)</span>
            <span className="font-bold tabular-nums">
              {data.meses_antiguedad} / {data.meses_carencia_requeridos} meses ({pctCarencia}%)
            </span>
          </div>
          <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#006799] to-emerald-600 transition-all"
              style={{ width: `${pctCarencia}%` }}
            />
          </div>
        </div>
      )}

      {abierto && data.historial.length > 0 && (
        <div className="overflow-x-auto border border-slate-200/80 rounded-xl text-xs">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200/80 text-slate-600 font-semibold">
                <th className="py-2 px-3">Período</th>
                <th className="py-2 px-3 text-right">Esperado 4%</th>
                <th className="py-2 px-3 text-right">Descontado</th>
                <th className="py-2 px-3">Estado</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.historial.map((h) => (
                <tr key={h.id}>
                  <td className="py-2 px-3 font-semibold text-slate-900 tabular-nums">{h.periodo}</td>
                  <td className="py-2 px-3 text-right tabular-nums text-slate-600">
                    {formatClp(h.monto_esperado)}
                  </td>
                  <td className="py-2 px-3 text-right tabular-nums font-bold text-slate-900">
                    {formatClp(h.monto_descontado_cod47)}
                  </td>
                  <td className="py-2 px-3">{renderEstadoBadge(h.estado)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
