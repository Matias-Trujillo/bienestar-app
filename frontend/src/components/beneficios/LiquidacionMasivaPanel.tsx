'use client';

import React from 'react';
import Link from 'next/link';
import { NominaMasivaResumen, SimularNominaResponse } from '@/types';
import { formatCurrency } from '@/lib/utils';
import {
  SnowflakeIcon,
  GiftIcon,
  RefreshCwIcon,
  CheckCircleIcon,
  XCircleIcon,
  SendIcon,
} from './Icons';

interface LiquidacionMasivaPanelProps {
  tipoBonoMasivo: 'invierno' | 'navidad';
  setTipoBonoMasivo: (tipo: 'invierno' | 'navidad') => void;
  porcentajeInvierno: number;
  setPorcentajeInvierno: (val: number) => void;
  porcentajeNavidad: number;
  setPorcentajeNavidad: (val: number) => void;
  sueldoBaseG15?: number;
  incluirDirectiva: boolean;
  setIncluirDirectiva: (val: boolean) => void;
  decretoMarco: string;
  setDecretoMarco: (val: string) => void;
  actaDirectorio: string;
  setActaDirectorio: (val: string) => void;
  simulacionResult: SimularNominaResponse | null;
  setSimulacionResult: (res: SimularNominaResponse | null) => void;
  nominasEmitidas: NominaMasivaResumen[];
  isSimulando: boolean;
  isEjecutando: boolean;
  onSimularNomina: (tipo: 'invierno' | 'navidad') => void;
  onEjecutarNomina: () => void;
  onAnularNominaPruebas?: (nominaId: number) => Promise<void> | void;
}

export const LiquidacionMasivaPanel: React.FC<LiquidacionMasivaPanelProps> = ({
  tipoBonoMasivo,
  setTipoBonoMasivo,
  porcentajeInvierno,
  setPorcentajeInvierno,
  porcentajeNavidad,
  setPorcentajeNavidad,
  sueldoBaseG15 = 750000,
  incluirDirectiva,
  setIncluirDirectiva,
  decretoMarco,
  setDecretoMarco,
  actaDirectorio,
  setActaDirectorio,
  simulacionResult,
  setSimulacionResult,
  nominasEmitidas,
  isSimulando,
  isEjecutando,
  onSimularNomina,
  onEjecutarNomina,
  onAnularNominaPruebas,
}) => {
  const [confirmarDeficit, setConfirmarDeficit] = React.useState(false);
  const [nominaPorDeshacer, setNominaPorDeshacer] = React.useState<NominaMasivaResumen | null>(null);
  const [anulandoNomina, setAnulandoNomina] = React.useState(false);

  const anioActualStr = String(new Date().getFullYear());
  const nominaInviernoAnio = nominasEmitidas.find(
    (n) => n.tipo_bono === 'invierno' && String(n.periodo || '').includes(anioActualStr)
  );
  const nominaNavidadAnio = nominasEmitidas.find(
    (n) => n.tipo_bono === 'navidad' && String(n.periodo || '').includes(anioActualStr)
  );

  React.useEffect(() => {
    setConfirmarDeficit(false);
  }, [simulacionResult]);

  const handleConfirmarDeshacer = async () => {
    if (!nominaPorDeshacer || !onAnularNominaPruebas) return;
    setAnulandoNomina(true);
    try {
      await onAnularNominaPruebas(nominaPorDeshacer.id);
      setNominaPorDeshacer(null);
    } finally {
      setAnulandoNomina(false);
    }
  };

  const hayDeficitProyectado =
    simulacionResult !== null && simulacionResult.fondos_suficientes === false;

  return (
    <div className="space-y-6">
      <div className="bg-white p-6 rounded-3xl border border-slate-200 shadow-sm space-y-6">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div>
            <span className="text-xs font-bold text-emerald-700 uppercase tracking-wider">
              HU-06 • Emisión Masiva Municipal (Invierno y Navidad)
            </span>
            <h2 className="text-xl font-extrabold text-slate-800 mt-0.5">
              Generación Masiva de Bonos de Calendario y Pago Bancario
            </h2>
            <p className="text-xs text-slate-500 max-w-3xl mt-1 leading-relaxed">
              Los socios no tramitan estos bonos en su portal. La Municipalidad genera el masivo en 1 clic, revisa el resumen (socios beneficiados, monto por usuario y monto total) y luego entra a <strong>Finanzas → Por Pagar</strong> para descargar el Excel oficial (.xlsx) y liquidar las transferencias.
            </p>
          </div>

          <label className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-slate-50 border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer shrink-0">
            <input
              type="checkbox"
              checked={incluirDirectiva}
              onChange={(e) => setIncluirDirectiva(e.target.checked)}
              className="rounded border-slate-300 text-[#006799] focus:ring-[#006799]"
            />
            <span>Incluir Directiva / Admin (≥ 6m)</span>
          </label>
        </div>

        {/* Selector de Escenario */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Escenario 1: Bono de Invierno */}
          <div
            onClick={() => setTipoBonoMasivo('invierno')}
            className={`p-5 rounded-2xl border cursor-pointer transition-all flex flex-col justify-between ${
              tipoBonoMasivo === 'invierno'
                ? 'border-blue-500 bg-blue-50/50 ring-2 ring-blue-500/20'
                : 'border-slate-200 hover:border-slate-300 bg-white'
            }`}
          >
            <div>
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-blue-700 bg-blue-100 px-2.5 py-0.5 rounded-full flex items-center gap-1">
                  <SnowflakeIcon className="w-3.5 h-3.5" /> Bono de Invierno Masivo
                </span>
                <span className="text-xs font-black text-blue-700">{porcentajeInvierno}% G15</span>
              </div>
              <h3 className="font-bold text-slate-800 text-sm mt-3">Última semana de julio (5% - 20%)</h3>
              {nominaInviernoAnio && (
                <div className="mt-1.5 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 text-[11px] font-semibold text-amber-900">
                  <span>
                    ✓ Ya emitida este año: <strong>{nominaInviernoAnio.codigo || `NOM-${nominaInviernoAnio.id}`}</strong> ({nominaInviernoAnio.estado})
                  </span>
                </div>
              )}
              <p className="text-xs text-slate-500 mt-1">
                Calcula el <strong>{porcentajeInvierno}%</strong> del Sueldo Base Grado 15 ({formatCurrency(sueldoBaseG15)}) hacia todos los socios habilitados (≥ 6 meses) y prepara el resumen + Excel para pago masivo.
              </p>

              {/* Slider de porcentaje configurable */}
              <div className="mt-3 p-3 bg-white rounded-xl border border-slate-200" onClick={(e) => e.stopPropagation()}>
                <div className="flex justify-between items-center text-xs mb-1">
                  <span className="font-semibold text-slate-700">Porcentaje sobre Base G15:</span>
                  <span className="font-black text-blue-700">
                    {porcentajeInvierno}% ({formatCurrency(Math.round((sueldoBaseG15 * porcentajeInvierno) / 100))})
                  </span>
                </div>
                <input
                  type="range"
                  min={5.0}
                  max={20.0}
                  step={0.5}
                  value={porcentajeInvierno}
                  onChange={(e) => setPorcentajeInvierno(parseFloat(e.target.value))}
                  className="w-full accent-blue-600"
                />
                <div className="flex justify-between text-[10px] text-slate-400 mt-0.5">
                  <span>5.0% (Mín.)</span>
                  <span>15.0% (Reglamento)</span>
                  <span>20.0% (Máx.)</span>
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setTipoBonoMasivo('invierno');
                onSimularNomina('invierno');
              }}
              disabled={isSimulando}
              className="mt-4 w-full py-2.5 px-3 text-xs font-bold text-white bg-blue-600 hover:bg-blue-700 rounded-xl transition flex items-center justify-center gap-1.5 shadow-sm cursor-pointer disabled:opacity-50"
            >
              <RefreshCwIcon className={`w-3.5 h-3.5 ${isSimulando && tipoBonoMasivo === 'invierno' ? 'animate-spin' : ''}`} />
              Generar Bono de Invierno Masivo ({porcentajeInvierno}%)
            </button>
          </div>

          {/* Escenario 2: Bono de Navidad */}
          <div
            onClick={() => setTipoBonoMasivo('navidad')}
            className={`p-5 rounded-2xl border cursor-pointer transition-all flex flex-col justify-between ${
              tipoBonoMasivo === 'navidad'
                ? 'border-indigo-500 bg-indigo-50/50 ring-2 ring-indigo-500/20'
                : 'border-slate-200 hover:border-slate-300 bg-white'
            }`}
          >
            <div>
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-indigo-700 bg-indigo-100 px-2.5 py-0.5 rounded-full flex items-center gap-1">
                  <GiftIcon className="w-3.5 h-3.5" /> Bono de Navidad Masivo
                </span>
                <span className="text-xs font-black text-indigo-700">{porcentajeNavidad}% G15</span>
              </div>
              <h3 className="font-bold text-slate-800 text-sm mt-3">Definido por Directorio (5% - 20%)</h3>
              {nominaNavidadAnio && (
                <div className="mt-1.5 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 text-[11px] font-semibold text-amber-900">
                  <span>
                    ✓ Ya emitida este año: <strong>{nominaNavidadAnio.codigo || `NOM-${nominaNavidadAnio.id}`}</strong> ({nominaNavidadAnio.estado})
                  </span>
                </div>
              )}
              <p className="text-xs text-slate-500 mt-1">
                Ajusta el porcentaje según excedentes presupuestarios, evalúa socios con ≥ 6 meses y genera el resumen + Excel para pago en cuentas.
              </p>

              {/* Slider de porcentaje según excedentes */}
              <div className="mt-3 p-3 bg-white rounded-xl border border-slate-200" onClick={(e) => e.stopPropagation()}>
                <div className="flex justify-between items-center text-xs mb-1">
                  <span className="font-semibold text-slate-700">Porcentaje fijado por Directorio:</span>
                  <span className="font-black text-indigo-700">
                    {porcentajeNavidad}% ({formatCurrency(Math.round((sueldoBaseG15 * porcentajeNavidad) / 100))})
                  </span>
                </div>
                <input
                  type="range"
                  min={5.0}
                  max={20.0}
                  step={0.5}
                  value={porcentajeNavidad}
                  onChange={(e) => setPorcentajeNavidad(parseFloat(e.target.value))}
                  className="w-full accent-indigo-600"
                />
                <div className="flex justify-between text-[10px] text-slate-400 mt-0.5">
                  <span>5.0% (Mín.)</span>
                  <span>12.5% (Sug.)</span>
                  <span>20.0% (Máx.)</span>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setTipoBonoMasivo('navidad');
                onSimularNomina('navidad');
              }}
              disabled={isSimulando}
              className="mt-4 w-full py-2.5 px-3 text-xs font-bold text-white bg-indigo-600 hover:bg-indigo-700 rounded-xl transition flex items-center justify-center gap-1.5 shadow-sm cursor-pointer disabled:opacity-50"
            >
              <RefreshCwIcon className={`w-3.5 h-3.5 ${isSimulando && tipoBonoMasivo === 'navidad' ? 'animate-spin' : ''}`} />
              Generar Bono de Navidad Masivo ({porcentajeNavidad}%)
            </button>
          </div>
        </div>

        {/* Nota explicativa transparente sobre el Sueldo Base Grado 15 */}
        <div className="p-3.5 rounded-2xl bg-sky-50/70 border border-sky-200 text-xs text-slate-700 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <span className="font-bold text-[#0c2b45]">
              ¿Cómo se calcula el Sueldo Base Grado 15 ({formatCurrency(sueldoBaseG15)})?
            </span>
            <p className="text-[11px] text-slate-600 mt-0.5 leading-relaxed">
              Por reglamento (Ley N° 19.754), el <strong>Grado 15</strong> actúa como parámetro único de igualdad para todos los socios en bonos sociales, sin importar su grado o remuneración individual (a diferencia del descuento mensual del 4%, que sí usa el sueldo individual de cada funcionario). Puedes actualizar este monto con el botón superior <strong>&ldquo;Ajustar Base G15&rdquo;</strong>.
            </p>
          </div>
        </div>

        {/* RESULTADOS DE LA SIMULACIÓN / RESUMEN EJECUTIVO */}
        {simulacionResult && (
          <div className="mt-6 space-y-4 border-t border-slate-200 pt-6 animate-fade-in">
            {/* Resumen del Proceso */}
            <div className="p-5 rounded-2xl bg-gradient-to-r from-slate-900 to-indigo-950 text-white flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <div>
                <span className="text-[11px] font-bold text-emerald-400 uppercase tracking-wider">
                  Resumen Ejecutivo Previo a Emisión
                </span>
                <h3 className="text-lg font-black">{simulacionResult.titulo}</h3>
                <p className="text-xs text-slate-300 mt-0.5">
                  Porcentaje: {simulacionResult.porcentaje_aplicado}% G15 • Monto por Usuario:{' '}
                  <strong className="text-white">{formatCurrency(simulacionResult.monto_unitario)}</strong>
                </p>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-center w-full lg:w-auto">
                <div className="p-2.5 rounded-xl bg-white/10 border border-white/10">
                  <span className="text-[10px] text-slate-300 block">Evaluados</span>
                  <span className="text-base font-bold text-white">{simulacionResult.total_socios_evaluados}</span>
                </div>
                <div className="p-2.5 rounded-xl bg-emerald-500/20 border border-emerald-500/30">
                  <span className="text-[10px] text-emerald-300 block">Beneficiados</span>
                  <span className="text-base font-extrabold text-emerald-300">
                    {simulacionResult.total_socios_beneficiados}
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-rose-500/20 border border-rose-500/30">
                  <span className="text-[10px] text-rose-300 block">Excluidos (&lt;6m)</span>
                  <span className="text-base font-extrabold text-rose-300">
                    {simulacionResult.total_socios_excluidos}
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-sky-500/20 border border-sky-400/30">
                  <span className="text-[10px] text-sky-200 block">Monto c/u</span>
                  <span className="text-sm font-extrabold text-sky-100">
                    {formatCurrency(simulacionResult.monto_unitario)}
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-white/15 border border-white/20 col-span-2 sm:col-span-1">
                  <span className="text-[10px] text-slate-200 block">Monto Total</span>
                  <span className="text-base font-black text-emerald-300">
                    {formatCurrency(simulacionResult.monto_total_requerido)}
                  </span>
                </div>
              </div>
            </div>

            {/* Indicador de Disponibilidad de Caja Real y Alerta de Déficit (Opción A) */}
            <div
              className={`p-4 rounded-2xl border text-xs space-y-2.5 ${
                hayDeficitProyectado
                  ? 'bg-rose-50/80 border-rose-300 text-rose-950'
                  : 'bg-emerald-50/70 border-emerald-200 text-emerald-950'
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-4 tabular-nums">
                  <span>
                    Saldo Caja Actual:{' '}
                    <strong>{formatCurrency(simulacionResult.saldo_caja_disponible ?? 0)}</strong>
                  </span>
                  <span>
                    Costo Nómina:{' '}
                    <strong>{formatCurrency(simulacionResult.monto_total_requerido)}</strong>
                  </span>
                  <span>
                    Saldo Proyectado:{' '}
                    <strong className={hayDeficitProyectado ? 'text-rose-700' : 'text-[#166534]'}>
                      {formatCurrency(simulacionResult.saldo_proyectado ?? 0)}
                    </strong>
                  </span>
                </div>
                {hayDeficitProyectado && (
                  <Link
                    href="/finanzas?tab=utm"
                    className="px-3 py-1.5 rounded-lg bg-white border border-rose-300 text-rose-700 font-bold hover:bg-rose-100 transition"
                  >
                    Ir a Finanzas (Registrar Ingreso) →
                  </Link>
                )}
              </div>

              {hayDeficitProyectado ? (
                <div className="space-y-2">
                  <p className="text-[11px] leading-relaxed text-rose-900">
                    <strong>Aviso de Déficit Presupuestario:</strong> Al emitir esta nómina sin haber
                    registrado ingresos suficientes (Subvención UTM o Planillas 4%), la Caja de
                    Tesorería quedará en saldo negativo por{' '}
                    <strong>{formatCurrency(simulacionResult.saldo_proyectado ?? 0)}</strong>. Puedes
                    ingresar primero los fondos en Finanzas o autorizar la emisión igualmente (podrás
                    deshacerla si ocurre cualquier inconveniente).
                  </p>
                  <label className="inline-flex items-center gap-2 font-bold text-rose-900 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={confirmarDeficit}
                      onChange={(e) => setConfirmarDeficit(e.target.checked)}
                      className="rounded border-rose-400 text-rose-600 focus:ring-rose-500"
                    />
                    <span>
                      Entiendo que quedará en déficit en Caja y autorizo emitir esta nómina masiva de
                      todas formas
                    </span>
                  </label>
                </div>
              ) : (
                <p className="text-[11px] text-[#166534]">
                  ✓ Existen fondos disponibles suficientes en Caja Real para respaldar esta emisión masiva.
                </p>
              )}
            </div>

            {/* Parámetros de Formalización */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
              <div>
                <label className="font-semibold text-slate-700 block mb-1">
                  Decreto Marco Alcaldicio Asociado:
                </label>
                <input
                  type="text"
                  value={decretoMarco}
                  onChange={(e) => setDecretoMarco(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="font-semibold text-slate-700 block mb-1">
                  Acta de Acuerdo Directorio:
                </label>
                <input
                  type="text"
                  value={actaDirectorio}
                  onChange={(e) => setActaDirectorio(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            {/* Tabla de Socios en la Nómina */}
            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden shadow-sm">
              <div className="p-3 bg-slate-50 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs font-bold text-slate-700">
                <span>Nómina Desglosada para Pago Masivo en Cuentas de Socios</span>
                <span className="text-slate-500 font-normal">
                  Estado inicial al emitir: Pendiente de Pago (pasa a Pagado al subir el Excel en Finanzas)
                </span>
              </div>
              <div className="overflow-x-auto max-h-96">
                <table className="w-full text-left border-collapse text-xs">
                  <thead className="bg-slate-100 text-slate-600 sticky top-0 font-semibold text-[11px]">
                    <tr>
                      <th className="py-2.5 px-3">Socio & RUN</th>
                      <th className="py-2.5 px-3">Banco</th>
                      <th className="py-2.5 px-3">N° Cuenta</th>
                      <th className="py-2.5 px-3">Antigüedad</th>
                      <th className="py-2.5 px-3">Criterio 6 Meses</th>
                      <th className="py-2.5 px-3">Monto CLP</th>
                      <th className="py-2.5 px-3">Ref. Pago</th>
                      <th className="py-2.5 px-3">Decreto Asociado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {simulacionResult.items.map((item, idx) => (
                      <tr
                        key={idx}
                        className={`transition ${
                          item.cumple_antiguedad ? 'hover:bg-slate-50' : 'bg-rose-50/40 text-slate-400'
                        }`}
                      >
                        <td className="py-2.5 px-3">
                          <span className={`font-bold block ${item.cumple_antiguedad ? 'text-slate-900' : 'text-slate-600'}`}>
                            {item.nombre_completo}
                          </span>
                          <span className="text-[10px] text-slate-400 font-mono">
                            {item.rut} • {item.departamento}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 text-slate-700 font-medium">
                          {item.banco_nombre || <span className="text-slate-400 italic">—</span>}
                        </td>
                        <td className="py-2.5 px-3 font-mono text-slate-700">
                          {item.numero_cuenta_bancaria || <span className="text-slate-400 italic">—</span>}
                        </td>
                        <td className="py-2.5 px-3 font-medium">{item.antiguedad_texto}</td>
                        <td className="py-2.5 px-3">
                          {item.cumple_antiguedad ? (
                            <span className="inline-flex items-center gap-1 text-emerald-700 font-bold bg-emerald-50 px-2 py-0.5 rounded-full text-[10px]">
                              <CheckCircleIcon className="w-3 h-3" /> Habilitado (≥6 meses)
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-rose-700 font-bold bg-rose-50 px-2 py-0.5 rounded-full text-[10px]">
                              <XCircleIcon className="w-3 h-3" /> Excluido: {item.motivo_exclusion || '< 6 meses'}
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 font-extrabold text-sm">
                          {item.cumple_antiguedad ? (
                            <span className="text-emerald-700">{formatCurrency(item.monto)}</span>
                          ) : (
                            <span className="text-slate-400">$0</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 font-mono font-bold text-slate-700">
                          {item.numero_cheque_sugerido || '-'}
                        </td>
                        <td className="py-2.5 px-3 text-[11px] text-slate-600">
                          {item.decreto_asociado || decretoMarco}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Botón de Emisión de Lote Masivo */}
            <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-3 pt-3">
              <button
                type="button"
                onClick={() => setSimulacionResult(null)}
                className="w-full sm:w-auto px-4 py-2.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-xl transition text-center cursor-pointer"
              >
                Descartar
              </button>
              <button
                type="button"
                onClick={onEjecutarNomina}
                disabled={
                  isEjecutando ||
                  simulacionResult.total_socios_beneficiados === 0 ||
                  (hayDeficitProyectado && !confirmarDeficit)
                }
                className="w-full sm:w-auto px-6 py-2.5 text-xs font-bold text-white bg-emerald-600 hover:bg-emerald-700 rounded-xl shadow-md transition flex items-center justify-center gap-2 text-center cursor-pointer disabled:opacity-50"
              >
                <SendIcon className={`w-4 h-4 ${isEjecutando ? 'animate-spin' : ''}`} />
                Confirmar y Emitir Nómina (Pendiente de Pago)
              </button>
            </div>
          </div>
        )}
      </div>

      {/* HISTORIAL DE NÓMINAS MASIVAS EMITIDAS (DESCARGA EXCEL BANCARIO + CONCILIACIÓN EN FINANZAS) */}
      <div className="bg-white p-6 rounded-3xl border border-slate-200 shadow-sm space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div>
            <h3 className="text-base font-extrabold text-slate-900">
              Nóminas Masivas Generadas y Estado de Pago Bancario
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Todas las nóminas emitidas pasan directo a la bandeja unificada{' '}
              <strong>Finanzas → Pagos Bancarios y Por Pagar</strong> para descargar su Excel oficial (.xlsx) editable uno a uno y liquidar o registrar rebotes.
            </p>
          </div>
          <Link
            href="/finanzas?tab=conciliacion&subtab=por_pagar"
            className="px-4 py-2 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 text-xs font-bold shrink-0 text-center transition"
          >
            Ir a Finanzas (Pagos Bancarios y Por Pagar) →
          </Link>
        </div>

        {nominasEmitidas.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-400">
            Aún no hay nóminas masivas generadas. Usa los botones superiores para generar Bono de Invierno o Bono de Navidad.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                  <th className="py-3 px-3">Código y Bono</th>
                  <th className="py-3 px-3">Período</th>
                  <th className="py-3 px-3 text-right">Beneficiados</th>
                  <th className="py-3 px-3 text-right">Monto c/u</th>
                  <th className="py-3 px-3 text-right">Monto Total</th>
                  <th className="py-3 px-3">Estado</th>
                  <th className="py-3 px-3 text-right">Acciones / Excel</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {nominasEmitidas.map((n) => {
                  const pagada = n.estado === 'PAGADA';
                  const parcial = n.estado === 'PAGO_PARCIAL';
                  return (
                    <tr key={n.id} className="hover:bg-slate-50/70">
                      <td className="py-3 px-3">
                        <span className="font-mono font-bold text-[#0c2b45] block">
                          {n.codigo || `NOM-${String(n.id).padStart(4, '0')}`}
                        </span>
                        <span className="text-[11px] text-slate-600">{n.titulo}</span>
                      </td>
                      <td className="py-3 px-3 text-slate-700 font-medium">{n.periodo}</td>
                      <td className="py-3 px-3 text-right tabular-nums">
                        <span className="font-bold text-slate-900">{n.total_socios_beneficiados}</span>
                        {n.total_socios_excluidos > 0 && (
                          <span className="block text-[10px] text-slate-400">
                            ({n.total_socios_excluidos} excl.)
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-3 text-right tabular-nums font-medium text-slate-700">
                        {formatCurrency(n.monto_unitario)}
                      </td>
                      <td className="py-3 px-3 text-right tabular-nums font-extrabold text-[#166534]">
                        {formatCurrency(n.monto_total_liquidado)}
                      </td>
                      <td className="py-3 px-3">
                        <span
                          className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-bold ${
                            pagada
                              ? 'bg-emerald-50 text-[#166534] border border-emerald-200'
                              : parcial
                              ? 'bg-orange-50 text-orange-800 border border-orange-200'
                              : 'bg-amber-50 text-amber-800 border border-amber-200'
                          }`}
                        >
                          {pagada
                            ? 'PAGADA (Banco)'
                            : parcial
                            ? 'PAGO PARCIAL (Faltantes)'
                            : 'PENDIENTE DE PAGO'}
                        </span>
                        {n.comprobante_banco_ref && (
                          <span className="block text-[10px] text-slate-500 mt-0.5 font-mono">
                            Ref: {n.comprobante_banco_ref}
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-3 text-right">
                        <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                          <Link
                            href={`/finanzas?tab=conciliacion&subtab=por_pagar&nomina_id=${n.id}`}
                            className={`px-2.5 py-1.5 rounded-lg font-bold inline-flex items-center gap-1 transition ${
                              pagada
                                ? 'bg-slate-100 hover:bg-slate-200 text-slate-700'
                                : 'bg-indigo-600 hover:bg-indigo-700 text-white shadow-xs'
                            }`}
                            title="Abrir directamente la bandeja Por Pagar de Finanzas filtrada para esta nómina y subir su Excel"
                          >
                            <span>{pagada ? 'Ver en Finanzas →' : 'Ir a Pagar / Subir Excel →'}</span>
                          </Link>
                          {/* [TEMPORAL_PRUEBAS] Quitar antes de la entrega final */}
                          {onAnularNominaPruebas && (
                            <button
                              type="button"
                              onClick={() => setNominaPorDeshacer(n)}
                              className="px-2.5 py-1.5 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-semibold cursor-pointer"
                              title="Deshacer esta nómina masiva (solicita confirmación previa)"
                            >
                              Deshacer
                            </button>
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
      </div>

      {/* Modal de Confirmación Explicativo al Deshacer Nómina Masiva */}
      {nominaPorDeshacer && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-amber-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-amber-600 to-rose-600 text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Deshacer Nómina Masiva</h3>
                <p className="text-[11px] text-amber-100 mt-0.5">
                  {nominaPorDeshacer.codigo || `NOM-${String(nominaPorDeshacer.id).padStart(4, '0')}`} •{' '}
                  {nominaPorDeshacer.periodo}
                </p>
              </div>
              <button
                type="button"
                disabled={anulandoNomina}
                onClick={() => setNominaPorDeshacer(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <div className="p-6 space-y-4 text-xs text-slate-700">
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-950 space-y-1">
                <div className="font-bold text-slate-900">{nominaPorDeshacer.titulo}</div>
                <div className="text-[11px] tabular-nums">
                  Beneficiados: <strong>{nominaPorDeshacer.total_socios_beneficiados} socios</strong> • Total:{' '}
                  <strong>{formatCurrency(nominaPorDeshacer.monto_total_liquidado)}</strong> • Estado:{' '}
                  <strong>{nominaPorDeshacer.estado}</strong>
                </div>
              </div>
              <p className="font-semibold text-slate-800">
                ¿Estás seguro de deshacer completamente esta nómina? Al confirmar:
              </p>
              <ul className="list-disc pl-5 space-y-1.5 text-slate-600 leading-relaxed">
                <li>
                  Se eliminarán las <strong>{nominaPorDeshacer.total_socios_beneficiados}</strong> asignaciones
                  generadas a los socios en este lote masivo (incluidos los pagos registrados dentro de esta nómina).
                </li>
                <li>
                  Se retirará este lote de <strong>Finanzas → Pagos Bancarios y Por Pagar</strong>.
                </li>
                <li>
                  El período <strong>{nominaPorDeshacer.periodo}</strong> quedará libre para volver a emitir el bono desde cero.
                </li>
                <li>
                  Quedará respaldo inmutable en auditoría (<code>ANULAR_NOMINA_MASIVA_PRUEBAS</code>).
                </li>
              </ul>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  disabled={anulandoNomina}
                  onClick={() => setNominaPorDeshacer(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={anulandoNomina}
                  onClick={handleConfirmarDeshacer}
                  className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {anulandoNomina ? 'Deshaciendo...' : 'Sí, Deshacer Nómina'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
