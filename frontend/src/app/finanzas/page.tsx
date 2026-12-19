'use client';

// Módulo de Control Financiero: dashboard de tesorería, aporte municipal UTM, conciliación y nómina 4%.

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { BarChart3, Building2, FileSpreadsheet, Landmark } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { fetchFromApi } from '@/lib/api';
import { NominaResponse } from '@/types';
import AporteMunicipalUtmPanel from '@/components/finanzas/AporteMunicipalUtmPanel';
import ConciliacionBancariaPanel from '@/components/finanzas/ConciliacionBancariaPanel';
import { HistorialCuotas4PctModal } from '@/components/finanzas/HistorialCuotas4PctModal';
import TesoreriaDashboard from '@/components/finanzas/TesoreriaDashboard';
import {
  AporteMunicipalUtm,
  EstadoFinanciero,
  Padron31Dic,
  SimulacionUtmDraft,
  formatClp,
} from '@/components/finanzas/types';

type TabFinanzas = 'dashboard' | 'utm' | 'conciliacion' | 'nomina';

const ROLES_REGISTRO_UTM = new Set(['PRESIDENTE', 'SECRETARIO', 'TESORERO', 'ADMIN', 'SUPERUSUARIO']);

// Genera y descarga en tiempo real la planilla CSV compatible con Excel (UTF-8 BOM) para Recursos Humanos.
function exportarNominaRetencionesCsv(nomina: NominaResponse | null): void {
  const filas = nomina?.socios || [];
  const headers = [
    'Folio',
    'RUN',
    'Funcionario Municipal',
    'Grado / Unidad',
    'Calidad Contractual',
    'Porcentaje Retencion',
    'Fecha Sesion Aprobacion',
    'Numero Acta',
    'Inicio Descuento',
    'Fin Carencia (6m)',
    'Cargas Legales',
  ];
  const csvRows = [
    headers.join(';'),
    ...filas.map((s) =>
      [
        s.folio,
        s.run,
        `"${(s.nombreCompleto || '').replace(/"/g, '""')}"`,
        `"${(s.grado || '').replace(/"/g, '""')}"`,
        s.calidadContractual,
        `${s.porcentajeRetencion}%`,
        s.fechaSesionAprobacion,
        `"${(s.numeroActa || 'Acta Ordinaria').replace(/"/g, '""')}"`,
        s.inicioDescuento,
        s.finCarencia,
        String(s.cargasLegales ?? 0),
      ].join(';')
    ),
  ];
  const contenido = '\uFEFF' + csvRows.join('\r\n');
  const blob = new Blob([contenido], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `Nomina_Retenciones_4pct_Peralillo_${nomina?.periodo || String(new Date().getFullYear())}.csv`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

const FinanzasSummarySection: React.FC<{ nomina: NominaResponse | null }> = ({ nomina }) => (
  <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 min-w-0">
    <div className="lg:col-span-7 card-modern-interactive p-6 flex flex-col justify-between min-w-0">
      <div>
        <span className="text-xs font-medium text-[#006799] block">
          Recaudación Mensual • Cuotas Sociales
        </span>
        <h2 className="text-base font-semibold text-slate-900 mt-0.5">
          Resumen de Cuotas Sociales por Descuento de Planilla
        </h2>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-4 pt-4 border-t border-slate-100 text-xs">
        <div className="p-3 rounded-xl bg-slate-50/90 border border-slate-200/70">
          <span className="text-xs text-slate-500 font-medium block">Tasa Estatutaria</span>
          <span className="text-base font-bold text-slate-900 tabular-nums mt-0.5 block">
            4,0% Sueldo Base
          </span>
        </div>
        <div className="p-3 rounded-xl bg-emerald-50/60 border border-emerald-200/70">
          <span className="text-xs text-[#166534] font-medium block">Padrón en Nómina</span>
          <span className="text-base font-bold text-[#166534] tabular-nums mt-0.5 block">
            {nomina ? `${nomina.totalSociosEnNomina} socios` : '—'}
          </span>
        </div>
        <div className="p-3 rounded-xl bg-sky-50/60 border border-sky-200/70">
          <span className="text-xs text-[#006799] font-medium block">Período Activo</span>
          <span className="text-base font-bold text-[#0c2b45] tabular-nums mt-0.5 block">
            {nomina?.periodo || `${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, '0')}`}
          </span>
        </div>
      </div>
    </div>

    <div className="lg:col-span-5 card-modern-interactive p-6 flex flex-col justify-between min-w-0">
      <div>
        <span className="text-xs font-medium text-[#166534] block">
          Auditoría y Rendición RRHH
        </span>
        <h3 className="text-base font-semibold text-slate-900 mt-0.5">
          Exportación Oficial a Remuneraciones
        </h3>
        <p className="text-xs text-slate-500 mt-1 leading-relaxed font-normal">
          Descarga la planilla oficial de descuento del 4% sobre sueldo base para cruce bancario y RRHH.
        </p>
      </div>
      <div className="pt-4 mt-4 border-t border-slate-100">
        <button
          onClick={() => exportarNominaRetencionesCsv(nomina)}
          className="w-full py-2.5 px-4 rounded-xl bg-gradient-to-r from-[#0c2b45] to-[#006799] hover:opacity-95 text-white flex items-center justify-between text-xs font-semibold shadow-sm transition-all cursor-pointer"
        >
          <span>Exportar Planilla de Retención 4%</span>
          <span className="text-xs bg-white/20 px-2.5 py-0.5 rounded-lg tabular-nums">CSV / Excel</span>
        </button>
      </div>
    </div>
  </div>
);

export default function FinanzasPage() {
  const { user, token, isAdminView, isLoading: authLoading } = useAuth();
  const router = useRouter();
  const anioActual = new Date().getFullYear();

  const [tabActiva, setTabActiva] = useState<TabFinanzas>('dashboard');
  const [subTabConciliacion, setSubTabConciliacion] = useState<'cod47' | 'pagos_bancos'>('cod47');
  const [nominaPorPagarFiltroId, setNominaPorPagarFiltroId] = useState<number | null>(null);
  const [tipoPorPagarFiltro, setTipoPorPagarFiltro] = useState<'TODOS' | 'MASIVO' | 'BENEFICIO' | 'REEMBOLSO'>('TODOS');
  const [totalPorPagar, setTotalPorPagar] = useState<number>(0);
  const [nomina, setNomina] = useState<NominaResponse | null>(null);
  const [padron, setPadron] = useState<Padron31Dic | null>(null);
  const [aportes, setAportes] = useState<AporteMunicipalUtm[]>([]);
  const [estadoFinanciero, setEstadoFinanciero] = useState<EstadoFinanciero | null>(null);
  const [cargandoDatos, setCargandoDatos] = useState(false);
  const [filtroSocio, setFiltroSocio] = useState('');
  const [draftRegistroUtm, setDraftRegistroUtm] = useState<SimulacionUtmDraft | null>(null);
  const [socioHistorialId, setSocioHistorialId] = useState<number | null>(null);

  const puedeRegistrarUtm = ROLES_REGISTRO_UTM.has(String(user?.rol || '').toUpperCase());

  // Consulta en paralelo los 4 endpoints financieros del backend (nómina 4%, padrón 31-dic, decretos UTM y balance)
  // para mantener sincronizados el Dashboard, las pestañas y el simulador sin recargar la página.
  const cargarTodoFinanzas = useCallback(async () => {
    if (!token || !isAdminView) return;
    setCargandoDatos(true);
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [nominaRes, padronRes, aportesRes, estadoRes, pendRes] = await Promise.allSettled([
        fetchFromApi<NominaResponse>('/afiliacion/nomina-retenciones', { headers }),
        fetchFromApi<Padron31Dic>(`/finanzas/aportes-utm/padron?anio=${anioActual}`, { headers }),
        fetchFromApi<AporteMunicipalUtm[]>('/finanzas/aportes-utm', { headers }),
        fetchFromApi<EstadoFinanciero>('/finanzas/', { headers }),
        fetchFromApi<{ total_pendientes?: number }>('/finanzas/pagos-pendientes', { headers }),
      ]);

      if (nominaRes.status === 'fulfilled') setNomina(nominaRes.value);
      if (padronRes.status === 'fulfilled') setPadron(padronRes.value);
      if (aportesRes.status === 'fulfilled') {
        setAportes(Array.isArray(aportesRes.value) ? aportesRes.value : []);
      }
      if (estadoRes.status === 'fulfilled') setEstadoFinanciero(estadoRes.value);
      if (pendRes.status === 'fulfilled') {
        setTotalPorPagar(Number(pendRes.value?.total_pendientes || 0));
      }
    } finally {
      setCargandoDatos(false);
    }
  }, [token, isAdminView, anioActual]);

  // Enlace directo desde Beneficios, Aprobaciones u otros módulos (?tab=conciliacion&subtab=por_pagar&nomina_id=X&tipo=BENEFICIO|REEMBOLSO)
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const params = new URLSearchParams(window.location.search);
    const tabParam = params.get('tab');
    const subTabParam = params.get('subtab');
    const nomIdParam = params.get('nomina_id');
    const tipoParam = (params.get('tipo') || '').toUpperCase();

    if (
      tabParam === 'conciliacion' ||
      subTabParam === 'por_pagar' ||
      subTabParam === 'bancoestado' ||
      subTabParam === 'pagos_bancos'
    ) {
      setTabActiva('conciliacion');
    } else if (tabParam === 'utm' || tabParam === 'nomina' || tabParam === 'dashboard') {
      setTabActiva(tabParam);
    }

    if (
      subTabParam === 'por_pagar' ||
      subTabParam === 'bancoestado' ||
      subTabParam === 'pagos_bancos'
    ) {
      setSubTabConciliacion('pagos_bancos');
    } else if (subTabParam === 'cod47') {
      setSubTabConciliacion('cod47');
    }

    if (
      tipoParam === 'MASIVO' ||
      tipoParam === 'BENEFICIO' ||
      tipoParam === 'REEMBOLSO' ||
      tipoParam === 'TODOS'
    ) {
      setTipoPorPagarFiltro(tipoParam);
    }

    if (nomIdParam) {
      const parsedId = Number.parseInt(nomIdParam, 10);
      if (!Number.isNaN(parsedId) && parsedId > 0) {
        setNominaPorPagarFiltroId(parsedId);
      }
    }
  }, []);

  useEffect(() => {
    if (!authLoading && user && !isAdminView) {
      router.replace('/');
      return;
    }
    cargarTodoFinanzas();
  }, [authLoading, user, isAdminView, router, cargarTodoFinanzas]);

  const sociosFiltrados = useMemo(() => {
    if (!nomina?.socios) return [];
    if (!filtroSocio.trim()) return nomina.socios;
    const q = filtroSocio.toLowerCase().trim();
    return nomina.socios.filter(
      (s) =>
        s.nombreCompleto.toLowerCase().includes(q) ||
        s.run.toLowerCase().includes(q) ||
        s.folio.toLowerCase().includes(q)
    );
  }, [nomina, filtroSocio]);

  // Cuando el usuario presiona "Usar en Decreto Oficial" en el Simulador UTM, guarda los valores simulados
  // en draftRegistroUtm y cambia automáticamente a la pestaña de Subvenciones para abrir el modal prellenado.
  const handleIrARegistroDesdeSimulador = useCallback((draft?: SimulacionUtmDraft) => {
    if (draft) {
      setDraftRegistroUtm(draft);
    }
    setTabActiva('utm');
  }, []);

  const limpiarDraft = useCallback(() => {
    setDraftRegistroUtm(null);
  }, []);

  return (
    <div className="space-y-6 animate-fade-in min-w-0">
      <div className="hero-institutional">
        <div className="h-1.5 w-full bg-gradient-to-r from-[#006799] via-[#78a200] via-[#cfa145] to-[#d94e28]" />
        <div className="p-6 sm:p-7 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="min-w-0">
            <span className="inline-flex items-center gap-1.5 px-3 py-0.5 rounded-full text-[11px] font-bold uppercase tracking-wider bg-white/10 text-sky-200 border border-white/15 mb-1.5">
              Módulo 4 • HU-07 & HU-08 • Tesorería y Presupuesto
            </span>
            <h1 className="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
              Dashboard Financiero, Subvención UTM y Retenciones (4%)
            </h1>
            <p className="text-xs sm:text-sm text-slate-300">
              Control presupuestario interactivo, registro oficial de aportes municipales en UTM y nómina auditable RRHH.
            </p>
          </div>
          <Link
            href="/"
            className="px-4 py-2 text-xs font-bold text-slate-100 bg-white/10 hover:bg-white/20 rounded-xl border border-white/15 shrink-0 transition-colors"
          >
            ← Hoja Socio
          </Link>
        </div>
      </div>

      {/* Barra de Pestañas Ejecutivas */}
      <div className="bg-white p-1.5 rounded-2xl border border-slate-200/90 shadow-xs flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => setTabActiva('dashboard')}
          className={`flex-1 sm:flex-none px-4 py-2.5 rounded-xl text-xs font-semibold transition-all cursor-pointer inline-flex items-center justify-center gap-2 ${tabActiva === 'dashboard'
            ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-sm'
            : 'text-slate-600 hover:bg-slate-100'
            }`}
        >
          <BarChart3 className="h-4 w-4" />
          <span>Dashboard Tesorería</span>
        </button>

        <button
          type="button"
          onClick={() => setTabActiva('utm')}
          className={`flex-1 sm:flex-none px-4 py-2.5 rounded-xl text-xs font-semibold transition-all cursor-pointer inline-flex items-center justify-center gap-2 ${tabActiva === 'utm'
            ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-sm'
            : 'text-slate-600 hover:bg-slate-100'
            }`}
        >
          <Landmark className="h-4 w-4" />
          <span>Subvenciones UTM (HU-08)</span>
          <span
            className={`px-2 py-0.5 rounded-full text-[10px] font-bold tabular-nums ${tabActiva === 'utm' ? 'bg-white/20 text-white' : 'bg-emerald-50 text-[#166534]'
              }`}
          >
            {aportes.length}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setTabActiva('conciliacion')}
          className={`flex-1 sm:flex-none px-4 py-2.5 rounded-xl text-xs font-semibold transition-all cursor-pointer inline-flex items-center justify-center gap-2 ${tabActiva === 'conciliacion'
              ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
            }`}
        >
          <Building2 className="h-4 w-4" />
          <span>Conciliación, Pagos y Bancos</span>
          {totalPorPagar > 0 && (
            <span
              className={`px-2 py-0.5 rounded-full text-[10px] font-bold tabular-nums ${tabActiva === 'conciliacion'
                  ? 'bg-amber-400 text-slate-900'
                  : 'bg-amber-100 text-amber-800 border border-amber-200'
                }`}
            >
              {totalPorPagar} por pagar
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setTabActiva('nomina')}
          className={`flex-1 sm:flex-none px-4 py-2.5 rounded-xl text-xs font-semibold transition-all cursor-pointer inline-flex items-center justify-center gap-2 ${tabActiva === 'nomina'
            ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-sm'
            : 'text-slate-600 hover:bg-slate-100'
            }`}
        >
          <FileSpreadsheet className="h-4 w-4" />
          <span>Nómina 4% RRHH</span>
          <span
            className={`px-2 py-0.5 rounded-full text-[10px] font-bold tabular-nums ${tabActiva === 'nomina' ? 'bg-white/20 text-white' : 'bg-sky-50 text-[#006799]'
              }`}
          >
            {nomina?.totalSociosEnNomina ?? 0}
          </span>
        </button>
      </div>

      {/* Contenido según Pestaña Activa */}
      {tabActiva === 'dashboard' && (
        <TesoreriaDashboard
          padron={padron}
          aportes={aportes}
          estadoFinanciero={estadoFinanciero}
          totalNomina4Pct={nomina?.totalSociosEnNomina ?? 0}
          puedeRegistrar={puedeRegistrarUtm}
          onIrARegistroUtm={handleIrARegistroDesdeSimulador}
        />
      )}

      {tabActiva === 'utm' && (
        <AporteMunicipalUtmPanel
          token={token}
          userRol={user?.rol}
          padron={padron}
          aportes={aportes}
          estadoFinanciero={estadoFinanciero}
          cargando={cargandoDatos}
          onRefresh={cargarTodoFinanzas}
          draftRegistro={draftRegistroUtm}
          onClearDraft={limpiarDraft}
        />
      )}

      {tabActiva === 'conciliacion' && (
        <ConciliacionBancariaPanel
          token={token}
          userRol={user?.rol}
          nomina={nomina}
          initialSubTab={subTabConciliacion}
          initialNominaId={nominaPorPagarFiltroId}
          initialTipoPago={tipoPorPagarFiltro}
          onRefreshFinanzas={cargarTodoFinanzas}
        />
      )}

      {tabActiva === 'nomina' && (
        <div className="space-y-6">
          <FinanzasSummarySection nomina={nomina} />

          <div className="card-modern overflow-hidden min-w-0">
            <div className="p-5 sm:px-6 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  Nómina Activa de Retenciones por Planilla (4% Sueldo Base) — HU-02
                </h2>
                <p className="text-xs text-slate-500 mt-0.5 font-normal">
                  Funcionarios admitidos en sesión ordinaria con retención mensual vigente
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2.5">
                <input
                  type="text"
                  value={filtroSocio}
                  onChange={(e) => setFiltroSocio(e.target.value)}
                  placeholder="Buscar por RUN, folio o nombre..."
                  className="px-3.5 py-2 text-xs bg-slate-50 border border-slate-200/90 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799] w-full sm:w-60"
                />
                <span className="px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-50 text-[#166534] border border-emerald-200/80 tabular-nums">
                  {sociosFiltrados.length} socios
                </span>
              </div>
            </div>

            {cargandoDatos && !nomina ? (
              <div className="p-10 text-center text-xs text-slate-400">Consultando nómina de retenciones...</div>
            ) : sociosFiltrados.length === 0 ? (
              <div className="p-10 text-center text-xs text-slate-400">
                No existen funcionarios en nómina para el filtro indicado.
              </div>
            ) : (
              <div className="w-full min-w-0">
                {/* Vista Móvil Apilada */}
                <div className="block md:hidden divide-y divide-slate-100">
                  {sociosFiltrados.map((s) => (
                    <div key={s.folio} className="p-4 space-y-2 hover:bg-slate-50/70 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900 tabular-nums">{s.folio} • {s.run}</span>
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-sky-50 text-[#006799] border border-sky-200/80 tabular-nums">
                          {s.porcentajeRetencion}% Base
                        </span>
                      </div>
                      <p className="font-medium text-slate-900">{s.nombreCompleto}</p>
                      <div className="flex items-center justify-between text-slate-500 pt-1">
                        <span>
                          {s.grado} • Cuota 4%: <strong className="text-slate-800">{formatClp(s.cuotaEsperadaClp || 30000)}</strong>
                        </span>
                        <span className="font-semibold text-[#166534] tabular-nums">{s.estadoPrevisional || 'Al día'}</span>
                      </div>
                      {s.socioId && (
                        <button
                          type="button"
                          onClick={() => setSocioHistorialId(s.socioId || null)}
                          className="mt-1 px-3 py-1 rounded-lg bg-sky-50 text-[#006799] border border-sky-200 font-semibold text-[11px] cursor-pointer"
                        >
                          Ver Historial 4%
                        </button>
                      )}
                    </div>
                  ))}
                </div>

                {/* Vista Desktop */}
                <div className="hidden md:block w-full overflow-hidden">
                  <table className="w-full table-fixed text-left text-xs border-collapse">
                    <thead>
                      <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                        <th className="w-[16%] py-3 px-4">Folio y RUN</th>
                        <th className="w-[24%] py-3 px-4">Funcionario Municipal</th>
                        <th className="w-[23%] py-3 px-4">Sueldo Base y Cuota 4%</th>
                        <th className="w-[20%] py-3 px-4">Carencia y Estado</th>
                        <th className="w-[17%] py-3 px-4 text-right">Historial 4%</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 text-xs">
                      {sociosFiltrados.map((s) => (
                        <tr key={s.folio} className="hover:bg-slate-50/80 transition-colors">
                          <td className="py-3 px-4 align-middle">
                            <div className="font-semibold text-slate-900 tabular-nums truncate">{s.folio}</div>
                            <div className="text-slate-500 font-normal tabular-nums truncate mt-0.5">{s.run}</div>
                          </td>
                          <td className="py-3 px-4 align-middle">
                            <div className="font-medium text-slate-900 truncate" title={s.nombreCompleto}>
                              {s.nombreCompleto}
                            </div>
                            <div className="text-slate-500 font-normal truncate mt-0.5">
                              {s.grado} • Cargas: <span className="tabular-nums font-medium">{s.cargasLegales}</span>
                            </div>
                          </td>
                          <td className="py-3 px-4 align-middle">
                            <div className="text-slate-800 font-semibold tabular-nums truncate">
                              Cuota 4%: {formatClp(s.cuotaEsperadaClp || 30000)}
                            </div>
                            <div className="text-slate-500 font-normal tabular-nums truncate mt-0.5">
                              Base: {formatClp(s.sueldoBaseClp || 750000)}
                            </div>
                          </td>
                          <td className="py-3 px-4 align-middle tabular-nums">
                            <div className="font-medium text-slate-800 truncate">
                              {s.mesesAntiguedad !== undefined ? `${s.mesesAntiguedad} meses` : s.finCarencia}
                            </div>
                            <span
                              className={`inline-block mt-0.5 px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                (s.estadoPrevisional || 'Al día').toLowerCase().includes('brecha')
                                  ? 'bg-rose-50 text-rose-700 border border-rose-200'
                                  : 'bg-emerald-50 text-[#166534] border border-emerald-200'
                              }`}
                            >
                              {s.estadoPrevisional || 'Al día'}
                            </span>
                          </td>
                          <td className="py-3 px-4 text-right align-middle">
                            {s.socioId ? (
                              <button
                                type="button"
                                onClick={() => setSocioHistorialId(s.socioId || null)}
                                className="px-3 py-1.5 rounded-lg text-[11px] font-bold text-[#006799] bg-sky-50 hover:bg-sky-100 border border-sky-200 transition cursor-pointer"
                              >
                                Ver Cartola
                              </button>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      <HistorialCuotas4PctModal
        socioId={socioHistorialId}
        token={token}
        onClose={() => setSocioHistorialId(null)}
      />
    </div>
  );
}
