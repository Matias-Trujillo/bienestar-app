'use client';

import React, { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Banknote,
  Building2,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Filter,
  RotateCcw,
  Upload,
} from 'lucide-react';
import { API_BASE_URL, fetchFromApi } from '@/lib/api';
import { NominaResponse } from '@/types';
import { formatClp } from './types';

interface ConciliacionResumen {
  id: number;
  codigo: string;
  periodo: string;
  archivo_rrhh_nombre: string;
  monto_declarado_rrhh: number;
  monto_cartola_banco: number;
  diferencia_clp: number;
  comprobante_banco_ref: string;
  total_socios_evaluados: number;
  socios_al_dia: number;
  socios_con_brecha: number;
  estado: string;
  observaciones: string;
  registrado_por_nombre: string | null;
  created_at: string;
}

interface PagoAporteDetalle {
  id: number;
  conciliacion_id: number;
  socio_id: number | null;
  socio_rut: string;
  socio_nombre: string;
  periodo: string;
  monto_esperado: number;
  monto_descontado_cod47: number;
  diferencia: number;
  sueldo_base_registrado?: number;
  sueldo_base_estimado_rrhh?: number | null;
  cambio_detectado?: boolean;
  antiguedad_aplicada?: boolean;
  estado: string;
  motivo_brecha: string;
  regularizado_por_nombre: string | null;
  regularizado_at: string | null;
}

interface ConciliacionDetalle extends ConciliacionResumen {
  detalles: PagoAporteDetalle[];
}

interface NominaMasivaPendiente {
  nomina_id: number;
  codigo: string;
  tipo_bono: string;
  titulo: string;
  periodo: string;
  total_socios_beneficiados: number;
  monto_unitario: number;
  monto_total_liquidado: number;
  socios_pagados?: number;
  socios_pendientes?: number;
  socios_rebotados?: number;
  monto_pendiente_clp?: number;
  estado: string;
  decreto_marco?: string | null;
  created_at: string;
}

interface FilaCod47Parsed {
  rut: string;
  nombre: string;
  monto_esperado: number;
  monto_descontado: number;
  observacion: string;
}

interface PagoPendienteItem {
  id_registro: string;
  origen_tipo: 'MASIVO' | 'BENEFICIO' | 'REEMBOLSO';
  categoria_tramite?: string;
  nomina_masiva_id?: number | null;
  codigo_lote: string;
  tipo_solicitud: string;
  socio_id: number;
  socio_rut: string;
  socio_nombre: string;
  socio_email?: string | null;
  departamento: string;
  banco_socio?: string;
  numero_cuenta_socio?: string;
  monto_clp: number;
  estado_pago: 'POR_PAGAR' | 'REBOTADO' | string;
  nro_comprobante_banco?: string | null;
  observacion_pago?: string | null;
  fecha_aprobacion?: string | null;
}

interface PagosPendientesResumen {
  total_pendientes: number;
  total_rebotados: number;
  monto_total_por_pagar: number;
  total_masivos: number;
  monto_masivos: number;
  total_beneficios_ind: number;
  monto_beneficios_ind: number;
  total_reembolsos: number;
  monto_reembolsos: number;
  items: PagoPendienteItem[];
}

interface ImportarExcelPagoDetalle {
  id_registro: string;
  socio_nombre: string;
  monto_clp: number;
  estado_recibido: string;
  resultado: string;
  observacion?: string;
}

interface ImportarExcelPagosOut {
  archivo_nombre: string;
  total_filas_leidas: number;
  total_pagados: number;
  monto_total_pagado: number;
  total_rebotados: number;
  total_aun_pendientes: number;
  monto_aun_pendiente: number;
  omitidos: number;
  nominas_cerradas: string[];
  nominas_parciales: string[];
  detalles: ImportarExcelPagoDetalle[];
}

interface PagoLiquidadoItem {
  id_registro: string;
  origen_tipo: 'MASIVO' | 'BENEFICIO' | 'REEMBOLSO' | string;
  categoria_tramite?: string;
  nomina_masiva_id?: number | null;
  codigo_lote: string;
  tipo_solicitud: string;
  socio_id?: number | null;
  socio_rut: string;
  socio_nombre: string;
  departamento: string;
  banco_socio?: string;
  numero_cuenta_socio?: string;
  monto_clp: number;
  estado_lote?: string;
  nro_comprobante_banco?: string;
  fecha_pago?: string;
}

interface PagosLiquidadosResumen {
  total_liquidados: number;
  monto_total_liquidado: number;
  items: PagoLiquidadoItem[];
}

interface RevertirPagoItemOut {
  id_registro: string;
  socio_nombre: string;
  monto_clp: number;
  estado_nuevo: string;
  nomina_codigo?: string | null;
  nomina_estado_nuevo?: string | null;
  mensaje: string;
}

interface Props {
  token: string | null;
  userRol?: string;
  nomina: NominaResponse | null;
  initialSubTab?: 'cod47' | 'pagos_bancos' | 'bancoestado' | 'por_pagar';
  initialNominaId?: number | null;
  initialTipoPago?: 'TODOS' | 'MASIVO' | 'BENEFICIO' | 'REEMBOLSO';
  onRefreshFinanzas?: () => Promise<void>;
}

const ROLES_OPERACION = new Set(['PRESIDENTE', 'SECRETARIO', 'TESORERO', 'ADMIN', 'SUPERUSUARIO']);

function parseMontoClp(raw: string): number {
  const texto = (raw || '').trim().replace(/^"|"$/g, '');
  // Si Excel guardó decimales al final (ej. "50000,00" o "50.000,00"), recorta solo los 1-2 dígitos decimales
  const sinDecimales = texto.replace(/[.,]\d{1,2}$/, '');
  const limpio = sinDecimales.replace(/[^0-9-]/g, '');
  const num = Number.parseInt(limpio, 10);
  return Number.isNaN(num) ? 0 : Math.max(0, num);
}

function normalizarHeader(h: string): string {
  return (h || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]/g, '');
}

function buscarColumna(
  headersNorm: string[],
  keywords: string[],
  excluirIndices: number[] = []
): number {
  // Busca por orden de prioridad de palabra clave para evitar colisiones (ej. Monto_Esperado vs Monto_Descontado)
  for (const k of keywords) {
    const idx = headersNorm.findIndex(
      (h, i) => !excluirIndices.includes(i) && h.includes(k)
    );
    if (idx !== -1) return idx;
  }
  return -1;
}

function splitCsvLine(line: string, sep: string): string[] {
  const resultado: string[] = [];
  let actual = '';
  let enComillas = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === '"') {
      if (enComillas && line[i + 1] === '"') {
        actual += '"';
        i += 1;
      } else {
        enComillas = !enComillas;
      }
    } else if (ch === sep && !enComillas) {
      resultado.push(actual.trim());
      actual = '';
    } else {
      actual += ch;
    }
  }
  resultado.push(actual.trim());
  return resultado;
}

function descargarCsv(nombreArchivo: string, lineas: string[]): void {
  const contenido = '\uFEFF' + lineas.join('\r\n');
  const blob = new Blob([contenido], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = nombreArchivo;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export default function ConciliacionBancariaPanel({
  token,
  userRol,
  nomina,
  initialSubTab,
  initialNominaId,
  initialTipoPago,
  onRefreshFinanzas,
}: Props) {
  const anioActual = new Date().getFullYear();
  const mesActual = `${anioActual}-${String(new Date().getMonth() + 1).padStart(2, '0')}`;
  const rolUpper = String(userRol || '').toUpperCase();
  const puedeOperar = ROLES_OPERACION.has(rolUpper);
  // [TEMPORAL_PRUEBAS] Quitar antes de la entrega final del proyecto
  const puedeRevertirPruebas = new Set([
    'PRESIDENTE',
    'TESORERO',
    'ADMIN',
    'SUPERUSUARIO',
  ]).has(rolUpper);

  const [subTab, setSubTab] = useState<'cod47' | 'pagos_bancos'>(
    initialSubTab === 'cod47' || !initialSubTab ? 'cod47' : 'pagos_bancos'
  );
  const [filtroNominaId, setFiltroNominaId] = useState<number | null>(initialNominaId ?? null);
  const [filtroTipoPago, setFiltroTipoPago] = useState<'TODOS' | 'MASIVO' | 'BENEFICIO' | 'REEMBOLSO'>(
    initialTipoPago || 'TODOS'
  );
  const [pagosPendientes, setPagosPendientes] = useState<PagosPendientesResumen | null>(null);
  const [cargandoPagos, setCargandoPagos] = useState(false);
  const [descargandoExcel, setDescargandoExcel] = useState(false);
  const [archivoPagos, setArchivoPagos] = useState<File | null>(null);
  const [referenciaLotePagos, setReferenciaLotePagos] = useState('');
  const [importandoExcel, setImportandoExcel] = useState(false);
  const [resultadoImportExcel, setResultadoImportExcel] = useState<ImportarExcelPagosOut | null>(null);
  const [pagosLiquidados, setPagosLiquidados] = useState<PagosLiquidadosResumen | null>(null);
  const [cargandoLiquidados, setCargandoLiquidados] = useState(false);
  const [vistaTablaPagos, setVistaTablaPagos] = useState<'pendientes' | 'liquidados'>('pendientes');
  const [busquedaLiquidados, setBusquedaLiquidados] = useState('');
  const [pagoARevertir, setPagoARevertir] = useState<{
    id_registro: string;
    socio_nombre: string;
    monto_clp: number;
    codigo_lote?: string;
  } | null>(null);
  const [motivoReversion, setMotivoReversion] = useState('');
  const [revirtiendoPago, setRevirtiendoPago] = useState(false);

  const [conciliaciones, setConciliaciones] = useState<ConciliacionResumen[]>([]);
  const [detalleActivo, setDetalleActivo] = useState<ConciliacionDetalle | null>(null);
  const [nominasPendientes, setNominasPendientes] = useState<NominaMasivaPendiente[]>([]);
  const [cargando, setCargando] = useState(false);

  // [TEMPORAL_PRUEBAS] Modal de confirmación para deshacer/revertir planillas 4% durante pruebas
  const [planillaARevertir, setPlanillaARevertir] = useState<ConciliacionResumen | null>(null);
  const [revirtiendoPlanilla, setRevirtiendoPlanilla] = useState(false);

  // Estado formulario Cód. 47
  const [periodo, setPeriodo] = useState(mesActual);
  const [archivoRrhhNombre, setArchivoRrhhNombre] = useState('');
  const [filasCod47, setFilasCod47] = useState<FilaCod47Parsed[]>([]);
  const [montoBanco, setMontoBanco] = useState('');
  const [refBanco, setRefBanco] = useState('');
  const [obsConciliacion, setObsConciliacion] = useState('');
  const [procesandoCod47, setProcesandoCod47] = useState(false);
  const [generandoBorrador, setGenerandoBorrador] = useState(false);
  const [actualizandoSueldoId, setActualizandoSueldoId] = useState<number | null>(null);

  // Modal regularización
  const [aporteARegularizar, setAporteARegularizar] = useState<PagoAporteDetalle | null>(null);
  const [motivoReg, setMotivoReg] = useState('');
  const [montoReg, setMontoReg] = useState('');
  const [guardandoReg, setGuardandoReg] = useState(false);

  // Mensajes modernos
  const [mensajeOk, setMensajeOk] = useState<string | null>(null);
  const [mensajeError, setMensajeError] = useState<string | null>(null);

  const cargarDatos = useCallback(async () => {
    if (!token) return;
    setCargando(true);
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [planillasRes, nominasRes] = await Promise.allSettled([
        fetchFromApi<ConciliacionResumen[]>('/finanzas/conciliacion/planillas', { headers }),
        fetchFromApi<NominaMasivaPendiente[]>('/finanzas/conciliacion/nominas-masivas-pendientes', {
          headers,
        }),
      ]);
      if (planillasRes.status === 'fulfilled' && Array.isArray(planillasRes.value)) {
        setConciliaciones(planillasRes.value);
      }
      if (nominasRes.status === 'fulfilled' && Array.isArray(nominasRes.value)) {
        setNominasPendientes(nominasRes.value);
      }
    } finally {
      setCargando(false);
    }
  }, [token]);

  useEffect(() => {
    if (initialSubTab) {
      setSubTab(initialSubTab === 'cod47' ? 'cod47' : 'pagos_bancos');
    }
    if (initialNominaId !== undefined) {
      setFiltroNominaId(initialNominaId ?? null);
    }
    if (initialTipoPago) {
      setFiltroTipoPago(initialTipoPago);
    }
  }, [initialSubTab, initialNominaId, initialTipoPago]);

  const cargarPagosPendientes = useCallback(async () => {
    if (!token) return;
    setCargandoPagos(true);
    try {
      const params = new URLSearchParams();
      if (filtroNominaId) {
        params.set('nomina_id', String(filtroNominaId));
      }
      if (filtroTipoPago !== 'TODOS') {
        params.set('tipo', filtroTipoPago);
      }
      const qs = params.toString();
      const res = await fetchFromApi<PagosPendientesResumen>(
        `/finanzas/pagos-pendientes${qs ? `?${qs}` : ''}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      setPagosPendientes(res);
    } catch {
      // Mantiene el estado anterior si falla temporalmente
    } finally {
      setCargandoPagos(false);
    }
  }, [token, filtroNominaId, filtroTipoPago]);

  useEffect(() => {
    cargarPagosPendientes();
  }, [cargarPagosPendientes]);

  const cargarPagosLiquidados = useCallback(async () => {
    if (!token) return;
    setCargandoLiquidados(true);
    try {
      const params = new URLSearchParams();
      if (filtroNominaId) {
        params.set('nomina_id', String(filtroNominaId));
      }
      if (filtroTipoPago !== 'TODOS') {
        params.set('tipo', filtroTipoPago);
      }
      const qs = params.toString();
      const res = await fetchFromApi<PagosLiquidadosResumen>(
        `/finanzas/pagos-pendientes/liquidados${qs ? `?${qs}` : ''}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      setPagosLiquidados(res);
    } catch {
      // Mantiene estado previo ante fallos transitorios
    } finally {
      setCargandoLiquidados(false);
    }
  }, [token, filtroNominaId, filtroTipoPago]);

  useEffect(() => {
    cargarPagosLiquidados();
  }, [cargarPagosLiquidados]);

  const handleRevertirPagoItem = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !pagoARevertir) return;
    const motivoLimpio = motivoReversion.trim();
    if (motivoLimpio.length < 5) {
      setMensajeError('Ingresa un motivo claro de al menos 5 caracteres para revertir el pago.');
      return;
    }
    setRevirtiendoPago(true);
    setMensajeError(null);
    setMensajeOk(null);
    try {
      const res = await fetchFromApi<RevertirPagoItemOut>(
        `/finanzas/pagos-pendientes/${encodeURIComponent(pagoARevertir.id_registro)}/revertir`,
        {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ motivo: motivoLimpio }),
        }
      );
      setMensajeOk(res.mensaje);
      setPagoARevertir(null);
      setMotivoReversion('');
      await Promise.all([cargarDatos(), cargarPagosPendientes(), cargarPagosLiquidados()]);
      if (onRefreshFinanzas) {
        await onRefreshFinanzas();
      }
    } catch (err) {
      setMensajeError(err instanceof Error ? err.message : 'No fue posible revertir el pago.');
    } finally {
      setRevirtiendoPago(false);
    }
  };

  const handleDescargarExcelPorPagar = async (
    tipoOverride?: 'TODOS' | 'MASIVO' | 'BENEFICIO' | 'REEMBOLSO',
    nominaIdOverride?: number | null
  ) => {
    if (!token) return;
    setDescargandoExcel(true);
    setMensajeError(null);
    try {
      const tipoAplicar = tipoOverride ?? filtroTipoPago;
      const nominaAplicar = nominaIdOverride !== undefined ? nominaIdOverride : filtroNominaId;
      const params = new URLSearchParams();
      if (nominaAplicar && tipoAplicar !== 'BENEFICIO' && tipoAplicar !== 'REEMBOLSO') {
        params.set('nomina_id', String(nominaAplicar));
      }
      if (tipoAplicar !== 'TODOS') {
        params.set('tipo', tipoAplicar);
      }
      const qs = params.toString();
      const resp = await fetch(
        `${API_BASE_URL}/finanzas/pagos-pendientes/excel${qs ? `?${qs}` : ''}`,
        {
          method: 'GET',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      if (!resp.ok) {
        const txt = await resp.text();
        throw new Error(txt || 'No se pudo generar el Excel de cuentas por pagar.');
      }
      const blob = await resp.blob();
      const disposition = resp.headers.get('Content-Disposition') || '';
      const match = disposition.match(/filename="?([^"]+)"?/i);
      const filename =
        match?.[1] ||
        `Pagos_Pendientes_Bienestar_${new Date().toISOString().slice(0, 10)}.xlsx`;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      setMensajeOk(
        `Excel "${filename}" descargado con lista desplegable POR_PAGAR / PAGADO / REBOTADO en la columna Estado_Pago.`
      );
    } catch (err) {
      setMensajeError(err instanceof Error ? err.message : 'Error descargando Excel de pagos.');
    } finally {
      setDescargandoExcel(false);
    }
  };

  const handleImportarExcelPorPagar = async () => {
    if (!token || !archivoPagos) return;
    setImportandoExcel(true);
    setMensajeError(null);
    setMensajeOk(null);
    try {
      const formData = new FormData();
      formData.append('archivo', archivoPagos);
      formData.append('referencia_lote', referenciaLotePagos.trim());

      const resp = await fetch(`${API_BASE_URL}/finanzas/pagos-pendientes/importar-excel`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(
          typeof data?.detail === 'string'
            ? data.detail
            : 'No se pudo procesar el archivo Excel de pagos.'
        );
      }
      const resultado = data as ImportarExcelPagosOut;
      setResultadoImportExcel(resultado);
      setArchivoPagos(null);
      setMensajeOk(
        `Conciliación Excel procesada: ${resultado.total_pagados} pago(s) liquidado(s) por ${formatClp(
          resultado.monto_total_pagado
        )}. Restan ${resultado.total_aun_pendientes} cuenta(s) por pagar.`
      );
      await Promise.all([cargarDatos(), cargarPagosPendientes(), cargarPagosLiquidados()]);
      if (onRefreshFinanzas) {
        await onRefreshFinanzas();
      }
    } catch (err) {
      setMensajeError(err instanceof Error ? err.message : 'Error importando Excel de pagos.');
    } finally {
      setImportandoExcel(false);
    }
  };

  useEffect(() => {
    cargarDatos();
  }, [cargarDatos]);

  const totalDeclaradoPreview = filasCod47.reduce((acc, f) => acc + f.monto_descontado, 0);
  const borradorPeriodo = conciliaciones.find(
    (c) => c.periodo === periodo && c.estado === 'EN_REVISION'
  );
  const cambiosDetectadosPreview = filasCod47.filter(
    (f) => f.monto_descontado !== f.monto_esperado
  ).length;

  const exportarBorradorCsv = (detallesBorrador: PagoAporteDetalle[], periodoTarget: string) => {
    const header =
      'RUN;Nombre;Sueldo_Base_Sistema;Monto_Esperado_4pct;Monto_Descontado_Cod47;Observacion';
    const rows = detallesBorrador.map((d) => {
      const sueldo = d.sueldo_base_registrado || 750000;
      const obs = d.motivo_brecha || 'Descuento normal Cód. 47 (editar si hubo cambio en RRHH)';
      return `${d.socio_rut};"${(d.socio_nombre || '').replace(/"/g, '""')}";${sueldo};${d.monto_esperado};${d.monto_descontado_cod47};"${obs.replace(/"/g, '""')}"`;
    });
    descargarCsv(`Borrador_Revision_Cod47_${periodoTarget}.csv`, [header, ...rows]);
  };

  const handleGenerarBorrador = async () => {
    if (!token) return;
    setGenerandoBorrador(true);
    setMensajeError(null);
    setMensajeOk(null);
    try {
      const borrador = await fetchFromApi<ConciliacionDetalle>('/finanzas/conciliacion/borrador', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          periodo,
          observaciones: obsConciliacion.trim(),
        }),
      });
      setDetalleActivo(borrador);
      setMensajeOk(
        `Borrador ${borrador.codigo} generado en estado EN_REVISION (${borrador.total_socios_evaluados} socios). Descarga el Excel/CSV para validar o editar montos y luego súbelo para confirmar.`
      );
      await cargarDatos();
    } catch (err: unknown) {
      setMensajeError(err instanceof Error ? err.message : 'No fue posible generar el borrador 4%.');
    } finally {
      setGenerandoBorrador(false);
    }
  };

  const handleActualizarSueldoDesdeAporte = async (d: PagoAporteDetalle) => {
    if (!token || !d.sueldo_base_estimado_rrhh) return;
    setActualizandoSueldoId(d.id);
    setMensajeError(null);
    try {
      await fetchFromApi<PagoAporteDetalle>(
        `/finanzas/conciliacion/aportes/${d.id}/actualizar-sueldo`,
        {
          method: 'PATCH',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            nuevo_sueldo_base_clp: d.sueldo_base_estimado_rrhh,
            observacion: `Sueldo base actualizado a ${formatClp(d.sueldo_base_estimado_rrhh)} por aumento detectado en planilla ${d.periodo}.`,
          }),
        }
      );
      setMensajeOk(
        `Sueldo base de ${d.socio_nombre} actualizado a ${formatClp(d.sueldo_base_estimado_rrhh)} y registrado en auditoría.`
      );
      await Promise.all([
        cargarDatos(),
        abrirDetalleConciliacion(d.conciliacion_id),
        onRefreshFinanzas?.(),
      ]);
    } catch (err: unknown) {
      setMensajeError(err instanceof Error ? err.message : 'Error al actualizar sueldo base.');
    } finally {
      setActualizandoSueldoId(null);
    }
  };

  const descargarPlantillaCod47 = () => {
    if (detalleActivo && detalleActivo.estado === 'EN_REVISION' && detalleActivo.detalles.length > 0) {
      exportarBorradorCsv(detalleActivo.detalles, detalleActivo.periodo);
      return;
    }
    const socios = nomina?.socios || [];
    const header =
      'RUN;Nombre;Sueldo_Base_Sistema;Monto_Esperado_4pct;Monto_Descontado_Cod47;Observacion';
    const rows =
      socios.length > 0
        ? socios.map((s) => {
          const sueldo = s.sueldoBaseClp || 750000;
          const esperado = s.cuotaEsperadaClp || Math.round(sueldo * 0.04);
          return `${s.run};"${(s.nombreCompleto || '').replace(/"/g, '""')}";${sueldo};${esperado};${esperado};"Descuento normal Cód. 47"`;
        })
        : [
          '12.345.678-5;"Funcionario Ejemplo 1";750000;30000;30000;"Descuento normal Cód. 47"',
          '15.678.901-2;"Funcionario Ejemplo 2";750000;30000;36000;"Ejemplo aumento de sueldo (+20%)"',
        ];
    descargarCsv(`Plantilla_RRHH_Cod47_${periodo}.csv`, [header, ...rows]);
  };

  // Lee el archivo CSV de RRHH (Cód. 47) en el navegador, detecta columnas por nombre (RUN, Descontado, Esperado)
  // y precalcula el total declarado antes de enviarlo al backend.
  const handleSubirArchivoCod47 = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setMensajeError(null);
    const texto = await file.text();
    const lineas = texto
      .replace(/^\uFEFF/, '')
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);

    if (lineas.length < 2) {
      setMensajeError('El archivo debe tener al menos una fila de encabezado y una fila de datos.');
      return;
    }

    const sep = lineas[0].includes(';') ? ';' : ',';
    const headersNorm = splitCsvLine(lineas[0], sep).map(normalizarHeader);

    const idxRut = buscarColumna(headersNorm, ['run', 'rut', 'cedula']);
    const idxNombre = buscarColumna(headersNorm, ['nombre', 'funcionario', 'socio'], idxRut !== -1 ? [idxRut] : []);
    const idxEsperado = buscarColumna(
      headersNorm,
      ['esperado', 'teorico'],
      [idxRut, idxNombre].filter((i) => i !== -1)
    );
    const idxDescontado = buscarColumna(
      headersNorm,
      ['descontado', 'cod47', 'descuento', 'aporte', 'monto'],
      [idxRut, idxNombre, idxEsperado].filter((i) => i !== -1)
    );
    const idxObs = buscarColumna(
      headersNorm,
      ['obs', 'motivo', 'glosa'],
      [idxRut, idxNombre, idxEsperado, idxDescontado].filter((i) => i !== -1)
    );

    // Evitar confusión si se sube la nómina de salida (4% sin montos en CLP)
    if (
      headersNorm.some((h) => h.includes('porcentajeretencion') || h.includes('fincarencia')) &&
      idxDescontado === -1
    ) {
      setMensajeError(
        'Subiste la "Nómina de Retenciones 4%" (archivo que se envía a RRHH). Aquí debes cargar la planilla devuelta por RRHH con los montos descontados del Código 47 (o usa "Descargar Plantilla de Ejemplo").'
      );
      return;
    }

    const colRut = idxRut !== -1 ? idxRut : 0;
    const colNombre = idxNombre !== -1 ? idxNombre : 1;

    const parsed: FilaCod47Parsed[] = [];
    for (let i = 1; i < lineas.length; i += 1) {
      const cols = splitCsvLine(lineas[i], sep);
      if (cols.length < 3 || !cols[colRut]) continue;
      const tieneEsperado = idxEsperado !== -1 || (idxDescontado === -1 && cols.length >= 4);
      const colDesc = idxDescontado !== -1 ? idxDescontado : tieneEsperado ? 3 : 2;
      const colEsp = idxEsperado !== -1 ? idxEsperado : tieneEsperado ? 2 : colDesc;
      const montoDescontado = parseMontoClp(cols[colDesc] || '0');
      const montoEsperado = parseMontoClp(cols[colEsp] || '0');
      parsed.push({
        rut: cols[colRut],
        nombre: cols[colNombre] || '',
        monto_esperado: montoEsperado,
        monto_descontado: montoDescontado,
        observacion: idxObs !== -1 ? cols[idxObs] || '' : cols[4] || '',
      });
    }

    if (parsed.length === 0) {
      setMensajeError('No se encontraron filas válidas en la planilla RRHH.');
      return;
    }

    setArchivoRrhhNombre(file.name);
    setFilasCod47(parsed);
    const suma = parsed.reduce((acc, f) => acc + f.monto_descontado, 0);
    setMontoBanco(String(suma));
    // Permite volver a subir el mismo archivo si el usuario lo edita nuevamente en Excel
    e.target.value = '';
  };

  // Envía las filas parseadas del CSV y el depósito BancoEstado a POST /finanzas/conciliacion/planillas
  // y refresca el Dashboard financiero para sumar las cuotas 4% conciliadas al presupuesto real.
  const handleEjecutarConciliacionCod47 = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || filasCod47.length === 0) {
      setMensajeError('Primero carga un archivo CSV de planilla RRHH (Cód. 47).');
      return;
    }
    if (refBanco.trim().length < 2) {
      setMensajeError('Ingresa el número de comprobante o referencia del depósito bancario.');
      return;
    }

    setProcesandoCod47(true);
    setMensajeError(null);
    setMensajeOk(null);
    try {
      const endpoint = borradorPeriodo
        ? `/finanzas/conciliacion/planillas/${borradorPeriodo.id}/confirmar`
        : '/finanzas/conciliacion/planillas';
      const bodyPayload = borradorPeriodo
        ? {
            archivo_rrhh_nombre: archivoRrhhNombre || 'planilla_cod47_validada.csv',
            monto_cartola_banco: parseMontoClp(montoBanco),
            comprobante_banco_ref: refBanco.trim(),
            observaciones: obsConciliacion.trim(),
            filas_cod47: filasCod47,
          }
        : {
            periodo,
            archivo_rrhh_nombre: archivoRrhhNombre || 'planilla_cod47.csv',
            monto_cartola_banco: parseMontoClp(montoBanco),
            comprobante_banco_ref: refBanco.trim(),
            observaciones: obsConciliacion.trim(),
            filas_cod47: filasCod47,
          };

      const res = await fetchFromApi<ConciliacionDetalle>(endpoint, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(bodyPayload),
      });
      setDetalleActivo(res);
      const varCount = res.detalles.filter((d) => d.estado === 'VARIACION_SUELDO').length;
      setMensajeOk(
        `Conciliación ${res.codigo} confirmada: ${res.socios_al_dia} al día` +
          (varCount > 0 ? ` (${varCount} variación salarial detectada)` : '') +
          `, ${res.socios_con_brecha} con brecha. Antigüedad y estado previsional de los socios actualizados.`
      );
      setFilasCod47([]);
      setArchivoRrhhNombre('');
      setRefBanco('');
      setObsConciliacion('');
      await Promise.all([cargarDatos(), onRefreshFinanzas?.()]);
    } catch (err: unknown) {
      setMensajeError(err instanceof Error ? err.message : 'Error al procesar conciliación Cód. 47.');
    } finally {
      setProcesandoCod47(false);
    }
  };

  const abrirDetalleConciliacion = async (id: number) => {
    if (!token) return;
    try {
      const res = await fetchFromApi<ConciliacionDetalle>(`/finanzas/conciliacion/planillas/${id}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setDetalleActivo(res);
    } catch {
      setMensajeError('No fue posible cargar el detalle de la conciliación.');
    }
  };

  const handleRegularizar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !aporteARegularizar) return;
    if (motivoReg.trim().length < 4) {
      setMensajeError('Describe brevemente el motivo o respaldo de la regularización.');
      return;
    }

    setGuardandoReg(true);
    setMensajeError(null);
    try {
      await fetchFromApi<PagoAporteDetalle>(
        `/finanzas/conciliacion/aportes/${aporteARegularizar.id}/regularizar`,
        {
          method: 'PATCH',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            motivo_regularizacion: motivoReg.trim(),
            monto_regularizado: montoReg ? parseMontoClp(montoReg) : undefined,
          }),
        }
      );
      const concId = aporteARegularizar.conciliacion_id;
      setAporteARegularizar(null);
      setMotivoReg('');
      setMontoReg('');
      setMensajeOk('Brecha regularizada: cuota acreditada al socio (+1 mes) y registrada en auditoría.');
      await Promise.all([cargarDatos(), abrirDetalleConciliacion(concId), onRefreshFinanzas?.()]);
    } catch (err: unknown) {
      setMensajeError(err instanceof Error ? err.message : 'Error al regularizar brecha.');
    } finally {
      setGuardandoReg(false);
    }
  };

  // [TEMPORAL_PRUEBAS] Quitar función antes de la entrega final del proyecto
  const handleRevertirPlanillaPruebas = async () => {
    if (!token || !planillaARevertir) return;
    setRevirtiendoPlanilla(true);
    setMensajeError(null);
    setMensajeOk(null);
    try {
      const res = await fetchFromApi<{
        codigo: string;
        periodo: string;
        monto_revertido_clp: number;
        meses_antiguedad_revertidos: number;
        sueldos_base_restaurados: number;
      }>(`/finanzas/conciliacion/planillas/${planillaARevertir.id}`, {
        method: 'DELETE',
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (detalleActivo?.id === planillaARevertir.id) {
        setDetalleActivo(null);
      }
      setPlanillaARevertir(null);
      setMensajeOk(
        `[Modo Pruebas] Planilla ${res.codigo} (${res.periodo}) revertida: ` +
          `${formatClp(res.monto_revertido_clp)} descontados de caja, ` +
          `${res.meses_antiguedad_revertidos} mes(es) de antigüedad restaurado(s) y ` +
          `${res.sueldos_base_restaurados} sueldo(s) base restaurado(s).`
      );
      await Promise.all([cargarDatos(), onRefreshFinanzas?.()]);
    } catch (err: unknown) {
      setMensajeError(
        err instanceof Error ? err.message : 'No fue posible revertir la planilla.'
      );
    } finally {
      setRevirtiendoPlanilla(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* Mensajes globales */}
      {mensajeOk && (
        <div className="px-4 py-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-medium text-[#166534] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{mensajeOk}</span>
          </div>
          <button
            type="button"
            onClick={() => setMensajeOk(null)}
            className="font-bold text-sm text-emerald-800/70 hover:text-emerald-900 cursor-pointer"
          >
            ×
          </button>
        </div>
      )}
      {mensajeError && (
        <div className="px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-700 flex items-center justify-between gap-3">
          <span>{mensajeError}</span>
          <button
            type="button"
            onClick={() => setMensajeError(null)}
            className="font-bold text-sm text-rose-800/70 hover:text-rose-900 cursor-pointer"
          >
            ×
          </button>
        </div>
      )}

      {/* Selector unificado de 2 sub-flujos HU-07: Ingresos RRHH vs Pagos Bancarios y Por Pagar */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <button
          type="button"
          onClick={() => setSubTab('cod47')}
          className={`p-4 rounded-2xl border text-left transition-all cursor-pointer flex items-start gap-3 ${subTab === 'cod47'
              ? 'bg-sky-50/70 border-[#006799] shadow-xs'
              : 'bg-white border-slate-200 hover:bg-slate-50'
            }`}
        >
          <div className="h-10 w-10 rounded-xl bg-[#006799]/10 text-[#006799] flex items-center justify-center shrink-0">
            <FileSpreadsheet className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-bold text-slate-900">
              1. Planilla RRHH (Cód. 47 — 4%)
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">
              Cruza los descuentos mensuales de RRHH contra el padrón activo y el banco.
            </p>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setSubTab('pagos_bancos')}
          className={`p-4 rounded-2xl border text-left transition-all cursor-pointer flex items-start gap-3 ${subTab === 'pagos_bancos'
              ? 'bg-indigo-50/80 border-indigo-600 shadow-xs'
              : 'bg-white border-slate-200 hover:bg-slate-50'
            }`}
        >
          <div className="h-10 w-10 rounded-xl bg-indigo-100 text-indigo-700 flex items-center justify-center shrink-0">
            <Banknote className="h-5 w-5" />
          </div>
          <div className="flex-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold text-slate-900">
                2. Pagos Bancarios y Por Pagar (Masivos e Individuales)
              </span>
              <div className="flex items-center gap-1.5">
                {nominasPendientes.length > 0 && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 tabular-nums">
                    {nominasPendientes.length} lote(s) masivos
                  </span>
                )}
                {(pagosPendientes?.total_pendientes ?? 0) > 0 && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-600 text-white tabular-nums">
                    {pagosPendientes?.total_pendientes} por pagar
                  </span>
                )}
              </div>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">
              Apartado masivo (Invierno/Navidad), beneficios y reembolsos aprobados: descarga Excel .xlsx con Banco/Cuenta y marca PAGADO o REBOTADO uno a uno.
            </p>
          </div>
        </button>
      </div>

      {/* SUB-TAB 1: CONCILIACIÓN CÓD. 47 RRHH */}
      {subTab === 'cod47' && (
        <div className="space-y-5">
          {puedeOperar && (
            <form onSubmit={handleEjecutarConciliacionCod47} className="card-modern p-5 sm:p-6 space-y-4 text-xs">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-4">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    Flujo de Revisión y Conciliación Mensual 4% (Código 47)
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    1) Genera el borrador en revisión desde la web → 2) Descarga el Excel/CSV para validar o editar diferencias → 3) Sube el archivo validado para confirmar y actualizar perfiles.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    disabled={generandoBorrador}
                    onClick={handleGenerarBorrador}
                    className="px-3.5 py-2 rounded-xl bg-sky-50 hover:bg-sky-100 text-[#006799] border border-sky-200 font-semibold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                  >
                    <FileSpreadsheet className="h-3.5 w-3.5" />
                    <span>{generandoBorrador ? 'Generando...' : '1. Generar Borrador (En Revisión)'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={descargarPlantillaCod47}
                    className="px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>2. Descargar Excel/CSV</span>
                  </button>
                </div>
              </div>

              {borradorPeriodo && (
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 flex flex-wrap items-center justify-between gap-2">
                  <span>
                    <strong>Borrador activo en revisión:</strong> {borradorPeriodo.codigo} ({borradorPeriodo.periodo}) •{' '}
                    Proyección 4%: <strong>{formatClp(borradorPeriodo.monto_declarado_rrhh)}</strong> ({borradorPeriodo.total_socios_evaluados} socios). Aún no impacta caja ni antigüedad hasta confirmar.
                  </span>
                  <button
                    type="button"
                    onClick={() => abrirDetalleConciliacion(borradorPeriodo.id)}
                    className="px-2.5 py-1 rounded-lg bg-white border border-amber-300 text-amber-900 font-bold text-[11px] hover:bg-amber-100 cursor-pointer"
                  >
                    Revisar borrador
                  </button>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Período</label>
                  <input
                    type="month"
                    required
                    value={periodo}
                    onChange={(e) => setPeriodo(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    Monto Depósito Banco (CLP)
                  </label>
                  <input
                    type="number"
                    min={0}
                    required
                    placeholder="Ej: 640000"
                    value={montoBanco}
                    onChange={(e) => setMontoBanco(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799] tabular-nums"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    N° Comprobante Bancario
                  </label>
                  <input
                    type="text"
                    required
                    placeholder="Ej: TRF-BE-202611"
                    value={refBanco}
                    onChange={(e) => setRefBanco(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                  />
                </div>
              </div>

              <div className="p-4 rounded-xl border border-dashed border-slate-300 bg-slate-50/70 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <Upload className="h-5 w-5 text-[#006799] shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-800">
                        {archivoRrhhNombre || 'Seleccionar archivo CSV de RRHH (Cód. 47)'}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {filasCod47.length > 0
                          ? `${filasCod47.length} fila(s) leídas • Total RRHH: ${formatClp(totalDeclaradoPreview)}` +
                            (cambiosDetectadosPreview > 0
                              ? ` • ${cambiosDetectadosPreview} cambio(s)/diferencia(s) detectados`
                              : ' • Sin diferencias respecto a lo esperado')
                          : 'En Excel edita solo la columna Monto_Descontado_Cod47 (mayor = aumento salarial con botón 1-clic; menor o 0 = brecha).'}
                      </div>
                    </div>
                  </div>
                  <label className="px-4 py-2 rounded-xl bg-white border border-slate-300 hover:bg-slate-100 text-slate-700 font-semibold cursor-pointer text-center shrink-0">
                    Elegir archivo CSV
                    <input
                      type="file"
                      accept=".csv,.txt"
                      onChange={handleSubirArchivoCod47}
                      className="hidden"
                    />
                  </label>
                </div>

                {/* Vista previa inmediata de cambios detectados antes de confirmar */}
                {cambiosDetectadosPreview > 0 && (
                  <div className="rounded-xl bg-white border border-sky-200/80 p-3 space-y-2">
                    <div className="flex items-center justify-between gap-2 text-[11px] font-bold text-[#0c2b45]">
                      <span>Vista previa de diferencias detectadas en el archivo ({cambiosDetectadosPreview})</span>
                      <span className="text-[#006799] font-semibold">Se aplicarán al presionar Confirmar</span>
                    </div>
                    <div className="max-h-36 overflow-y-auto divide-y divide-slate-100">
                      {filasCod47
                        .filter((f) => f.monto_descontado !== f.monto_esperado)
                        .map((f, idx) => {
                          const esAumento = f.monto_descontado > f.monto_esperado && f.monto_esperado > 0;
                          const sueldoEstimado = Math.round(f.monto_descontado / 0.04);
                          return (
                            <div
                              key={`${f.rut}-${idx}`}
                              className="py-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] tabular-nums"
                            >
                              <div className="min-w-0">
                                <span className="font-semibold text-slate-800">{f.nombre || f.rut}</span>{' '}
                                <span className="text-slate-400">({f.rut})</span>
                              </div>
                              <div className="flex items-center gap-2 shrink-0">
                                <span className="text-slate-500">
                                  {formatClp(f.monto_esperado)} →{' '}
                                  <strong className="text-slate-900">{formatClp(f.monto_descontado)}</strong>
                                </span>
                                <span
                                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                    esAumento
                                      ? 'bg-sky-50 text-[#006799] border border-sky-200'
                                      : 'bg-rose-50 text-rose-700 border border-rose-200'
                                  }`}
                                >
                                  {esAumento
                                    ? `↑ Aumento (sueldo est. ${formatClp(sueldoEstimado)})`
                                    : `↓ Brecha (${formatClp(f.monto_descontado - f.monto_esperado)})`}
                                </span>
                              </div>
                            </div>
                          );
                        })}
                    </div>
                  </div>
                )}
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-1">
                <input
                  type="text"
                  placeholder="Observaciones opcionales de Tesorería..."
                  value={obsConciliacion}
                  onChange={(e) => setObsConciliacion(e.target.value)}
                  className="flex-1 px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                />
                <button
                  type="submit"
                  disabled={procesandoCod47 || filasCod47.length === 0}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-[#0c2b45] to-[#006799] hover:opacity-95 text-white font-semibold shadow-sm cursor-pointer disabled:opacity-50 shrink-0"
                >
                  {procesandoCod47
                    ? 'Confirmando y actualizando perfiles...'
                    : borradorPeriodo
                      ? `3. Confirmar Borrador (${borradorPeriodo.codigo})`
                      : '3. Ejecutar Conciliación Cód. 47'}
                </button>
              </div>
            </form>
          )}

          {/* Historial de Conciliaciones */}
          <div className="card-modern overflow-hidden">
            <div className="p-5 sm:px-6 border-b border-slate-100">
              <h3 className="text-sm font-bold text-slate-900">
                Historial de Conciliaciones Mensuales (RRHH vs. Bancos)
              </h3>
            </div>
            {cargando && conciliaciones.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400">Cargando conciliaciones...</div>
            ) : conciliaciones.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                Aún no hay conciliaciones Cód. 47 registradas. Descarga la plantilla de ejemplo arriba para probar tu primera conciliación.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                      <th className="py-3 px-4">Folio y Período</th>
                      <th className="py-3 px-4 text-right">RRHH (Cód. 47)</th>
                      <th className="py-3 px-4 text-right">Banco</th>
                      <th className="py-3 px-4">Cruce Socios</th>
                      <th className="py-3 px-4">Estado</th>
                      <th className="py-3 px-4 text-right">Detalle</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {conciliaciones.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-50/80">
                        <td className="py-3 px-4 tabular-nums">
                          <div className="font-semibold text-slate-900">{c.codigo}</div>
                          <div className="text-slate-500">{c.periodo} • {c.comprobante_banco_ref}</div>
                        </td>
                        <td className="py-3 px-4 text-right font-medium tabular-nums">
                          {formatClp(c.monto_declarado_rrhh)}
                        </td>
                        <td className="py-3 px-4 text-right font-semibold tabular-nums text-[#0c2b45]">
                          {formatClp(c.monto_cartola_banco)}
                        </td>
                        <td className="py-3 px-4 tabular-nums">
                          <span className="text-[#166534] font-semibold">{c.socios_al_dia} al día</span>
                          {' • '}
                          <span className={c.socios_con_brecha > 0 ? 'text-rose-700 font-semibold' : 'text-slate-400'}>
                            {c.socios_con_brecha} brecha(s)
                          </span>
                        </td>
                        <td className="py-3 px-4">
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${c.estado === 'CUADRADA'
                                ? 'bg-emerald-50 text-[#166534] border border-emerald-200'
                                : c.estado === 'EN_REVISION'
                                  ? 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                                  : c.estado === 'REGULARIZADA'
                                    ? 'bg-sky-50 text-[#006799] border border-sky-200'
                                    : 'bg-amber-50 text-amber-800 border border-amber-200'
                              }`}
                          >
                            {c.estado === 'EN_REVISION' ? 'EN REVISIÓN' : c.estado}
                          </span>
                        </td>
                        <td className="py-3 px-4 text-right">
                          <div className="inline-flex items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => abrirDetalleConciliacion(c.id)}
                              className="px-3 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                            >
                              Ver Socios
                            </button>
                            {/* [TEMPORAL_PRUEBAS] Quitar antes de la entrega final */}
                            {puedeRevertirPruebas && (
                              <button
                                type="button"
                                onClick={() => setPlanillaARevertir(c)}
                                title="Modo Pruebas: Deshacer esta planilla restaurando caja, meses y sueldos"
                                className="px-2.5 py-1 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-semibold inline-flex items-center gap-1 cursor-pointer"
                              >
                                <RotateCcw className="h-3 w-3" />
                                <span>Deshacer</span>
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Detalle socio a socio de la conciliación seleccionada */}
          {detalleActivo && (
            <div className="card-modern overflow-hidden">
              <div className="p-5 sm:px-6 border-b border-slate-100 flex items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    Detalle Socio a Socio — {detalleActivo.codigo} ({detalleActivo.periodo})
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Diferencia Banco vs RRHH: <span className="font-semibold">{formatClp(detalleActivo.diferencia_clp)}</span>
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {detalleActivo.estado === 'EN_REVISION' && (
                    <button
                      type="button"
                      onClick={() => exportarBorradorCsv(detalleActivo.detalles, detalleActivo.periodo)}
                      className="px-3 py-1.5 rounded-lg bg-sky-50 hover:bg-sky-100 text-xs font-bold text-[#006799] border border-sky-200 inline-flex items-center gap-1.5 cursor-pointer"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>Descargar Excel/CSV</span>
                    </button>
                  )}
                  {/* [TEMPORAL_PRUEBAS] Quitar antes de la entrega final */}
                  {puedeRevertirPruebas && (
                    <button
                      type="button"
                      onClick={() => setPlanillaARevertir(detalleActivo)}
                      className="px-3 py-1.5 rounded-lg bg-amber-50 hover:bg-amber-100 text-xs font-bold text-amber-800 border border-amber-200 inline-flex items-center gap-1.5 cursor-pointer"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      <span>Deshacer (Pruebas)</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setDetalleActivo(null)}
                    className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-xs font-semibold text-slate-600 cursor-pointer"
                  >
                    Cerrar detalle
                  </button>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                      <th className="py-3 px-4">Socio / RUN</th>
                      <th className="py-3 px-4 text-right">Esperado</th>
                      <th className="py-3 px-4 text-right">Descontado Cód. 47</th>
                      <th className="py-3 px-4">Estado y Motivo</th>
                      {puedeOperar && <th className="py-3 px-4 text-right">Acción</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {detalleActivo.detalles.map((d) => (
                      <tr key={d.id} className="hover:bg-slate-50/70">
                        <td className="py-3 px-4">
                          <div className="font-semibold text-slate-900">{d.socio_nombre}</div>
                          <div className="text-slate-500 tabular-nums">{d.socio_rut}</div>
                        </td>
                        <td className="py-3 px-4 text-right tabular-nums">
                          <div>{formatClp(d.monto_esperado)}</div>
                          {d.sueldo_base_registrado ? (
                            <div className="text-[10px] text-slate-400">
                              Base {formatClp(d.sueldo_base_registrado)}
                            </div>
                          ) : null}
                        </td>
                        <td className="py-3 px-4 text-right font-semibold tabular-nums">
                          {formatClp(d.monto_descontado_cod47)}
                        </td>
                        <td className="py-3 px-4">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span
                              className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                d.estado === 'AL_DIA'
                                  ? 'bg-emerald-50 text-[#166534]'
                                  : d.estado === 'VARIACION_SUELDO'
                                    ? 'bg-sky-50 text-[#006799] border border-sky-200'
                                    : d.estado === 'PENDIENTE_REVISION'
                                      ? 'bg-indigo-50 text-indigo-700'
                                      : d.estado === 'REGULARIZADO'
                                        ? 'bg-teal-50 text-teal-800'
                                        : 'bg-rose-50 text-rose-700'
                              }`}
                            >
                              {d.estado === 'AL_DIA'
                                ? 'Al día'
                                : d.estado === 'VARIACION_SUELDO'
                                  ? 'Aumento salarial detectado'
                                  : d.estado === 'PENDIENTE_REVISION'
                                    ? 'Pendiente revisión'
                                    : d.estado === 'REGULARIZADO'
                                      ? 'Regularizado'
                                      : 'Con brecha'}
                            </span>
                            {d.antiguedad_aplicada && (
                              <span className="text-[10px] font-semibold text-emerald-700 bg-emerald-50/70 px-1.5 py-0.5 rounded">
                                +1 mes
                              </span>
                            )}
                          </div>
                          {d.motivo_brecha && (
                            <div className="text-[11px] text-slate-500 mt-0.5">{d.motivo_brecha}</div>
                          )}
                        </td>
                        {puedeOperar && (
                          <td className="py-3 px-4 text-right">
                            {d.estado === 'BRECHA' ? (
                              <button
                                type="button"
                                onClick={() => {
                                  setAporteARegularizar(d);
                                  setMontoReg(String(d.monto_esperado || d.monto_descontado_cod47));
                                  setMotivoReg('');
                                }}
                                className="px-2.5 py-1 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-semibold cursor-pointer"
                              >
                                Regularizar
                              </button>
                            ) : d.estado === 'VARIACION_SUELDO' && d.sueldo_base_estimado_rrhh ? (
                              <button
                                type="button"
                                disabled={actualizandoSueldoId === d.id}
                                onClick={() => handleActualizarSueldoDesdeAporte(d)}
                                className="px-2.5 py-1 rounded-lg bg-sky-50 hover:bg-sky-100 text-[#006799] border border-sky-200 font-semibold cursor-pointer disabled:opacity-50"
                                title={`Actualizar sueldo base del socio a ${formatClp(d.sueldo_base_estimado_rrhh)}`}
                              >
                                {actualizandoSueldoId === d.id
                                  ? 'Actualizando...'
                                  : `Actualizar a ${formatClp(d.sueldo_base_estimado_rrhh)}`}
                              </button>
                            ) : (
                              <span className="text-slate-400 text-[11px]">
                                {d.estado === 'PENDIENTE_REVISION' ? 'En borrador' : 'OK'}
                              </span>
                            )}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ==================== SUBTAB 2 UNIFICADA: PAGOS BANCARIOS Y POR PAGAR ==================== */}
      {subTab === 'pagos_bancos' && (
        <div className="space-y-5">
          {/* Banner de filtro si viene directo desde Beneficios, Aprobaciones o Apartado Masivo */}
          {(filtroNominaId !== null || filtroTipoPago !== 'TODOS') && (
            <div className="px-4 py-3 rounded-xl bg-indigo-50 border border-indigo-200 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2 text-indigo-900">
                <Filter className="h-4 w-4 text-indigo-600 shrink-0" />
                <span>
                  Filtro activo:{' '}
                  <strong>
                    {filtroNominaId !== null
                      ? `Nómina Masiva #${filtroNominaId}`
                      : filtroTipoPago === 'BENEFICIO'
                      ? 'Solo Beneficios Individuales Aprobados'
                      : filtroTipoPago === 'REEMBOLSO'
                      ? 'Solo Reembolsos Médicos Aprobados'
                      : 'Solo Nóminas Masivas'}
                  </strong>
                  . El Excel descargado incluirá exactamente estas cuentas con el detalle de cada trámite.
                </span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setFiltroNominaId(null);
                  setFiltroTipoPago('TODOS');
                }}
                className="px-3 py-1 rounded-lg bg-white border border-indigo-200 text-indigo-700 font-semibold hover:bg-indigo-100 cursor-pointer"
              >
                Ver todas las cuentas por pagar
              </button>
            </div>
          )}

          {/* Bloque A: KPIs Resumen Interactivos (clic filtra al instante) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
            <button
              type="button"
              onClick={() => {
                setFiltroNominaId(null);
                setFiltroTipoPago('TODOS');
              }}
              className={`p-4 rounded-2xl bg-gradient-to-br from-slate-900 to-[#0c2b45] text-white shadow-sm text-left cursor-pointer transition hover:opacity-95 ${
                filtroTipoPago === 'TODOS' && filtroNominaId === null
                  ? 'ring-2 ring-sky-400 ring-offset-1'
                  : ''
              }`}
            >
              <div className="text-[11px] font-semibold uppercase tracking-wider text-sky-200">
                Total Por Pagar Pendiente
              </div>
              <div className="text-xl font-black mt-1 tabular-nums">
                {formatClp(pagosPendientes?.monto_total_por_pagar ?? 0)}
              </div>
              <div className="text-[11px] text-sky-100/90 mt-1 tabular-nums">
                {pagosPendientes?.total_pendientes ?? 0} cuenta(s) pendiente(s)
                {(pagosPendientes?.total_rebotados ?? 0) > 0 && (
                  <span className="ml-1.5 px-1.5 py-0.5 rounded bg-rose-500/90 text-white font-bold">
                    {pagosPendientes?.total_rebotados} rebotada(s)
                  </span>
                )}
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setFiltroNominaId(null);
                setFiltroTipoPago('MASIVO');
              }}
              className={`p-4 rounded-2xl bg-white border text-left cursor-pointer transition hover:bg-indigo-50/40 shadow-xs ${
                filtroTipoPago === 'MASIVO' && filtroNominaId === null
                  ? 'border-indigo-600 ring-2 ring-indigo-200'
                  : 'border-indigo-200/80'
              }`}
            >
              <div className="text-[11px] font-semibold uppercase tracking-wider text-indigo-700">
                Apartado Masivo (Bonos)
              </div>
              <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">
                {formatClp(pagosPendientes?.monto_masivos ?? 0)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1 tabular-nums">
                {pagosPendientes?.total_masivos ?? 0} cuenta(s) (Invierno / Navidad)
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setFiltroNominaId(null);
                setFiltroTipoPago('BENEFICIO');
              }}
              className={`p-4 rounded-2xl bg-white border text-left cursor-pointer transition hover:bg-sky-50/40 shadow-xs ${
                filtroTipoPago === 'BENEFICIO'
                  ? 'border-[#006799] ring-2 ring-sky-200'
                  : 'border-sky-200/80'
              }`}
            >
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#006799]">
                Beneficios Individuales
              </div>
              <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">
                {formatClp(pagosPendientes?.monto_beneficios_ind ?? 0)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1 tabular-nums">
                {pagosPendientes?.total_beneficios_ind ?? 0} solicitud(es) por pagar
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setFiltroNominaId(null);
                setFiltroTipoPago('REEMBOLSO');
              }}
              className={`p-4 rounded-2xl bg-white border text-left cursor-pointer transition hover:bg-emerald-50/40 shadow-xs ${
                filtroTipoPago === 'REEMBOLSO'
                  ? 'border-[#166534] ring-2 ring-emerald-200'
                  : 'border-emerald-200/80'
              }`}
            >
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#166534]">
                Reembolsos Médicos
              </div>
              <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">
                {formatClp(pagosPendientes?.monto_reembolsos ?? 0)}
              </div>
              <div className="text-[11px] text-slate-500 mt-1 tabular-nums">
                {pagosPendientes?.total_reembolsos ?? 0} reembolso(s) aprobado(s)
              </div>
            </button>
          </div>

          {/* Bloque B: Paso 1 (Descargar Excel .xlsx editable) y Paso 2 (Subir Excel .xlsx y Liquidar) */}
          {puedeOperar && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {/* Paso 1: Descargar */}
              <div className="card-modern p-5 space-y-3 border border-indigo-100">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-200">
                      PASO 1 • EXPORTAR EXCEL CON DESPLEGABLE
                    </span>
                    <h3 className="text-sm font-bold text-slate-900 mt-1.5">
                      Descargar Planilla Excel (.xlsx) para Transferencias
                    </h3>
                  </div>
                </div>
                <p className="text-xs text-slate-600 leading-relaxed">
                  Incluye <strong>Banco</strong>, <strong>N° Cuenta</strong> y un selector en{' '}
                  <code className="px-1.5 py-0.5 bg-slate-100 rounded font-bold text-indigo-700">
                    Estado_Pago
                  </code>{' '}
                  (<strong>POR_PAGAR</strong>, <strong className="text-emerald-700">PAGADO</strong> o{' '}
                  <strong className="text-rose-700">REBOTADO</strong>) para editar socio por socio. Si queda pendiente o rebotado, seguirá aquí para el próximo Excel.
                </p>
                <div className="pt-1 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={descargandoExcel || (pagosPendientes?.total_pendientes ?? 0) === 0}
                    onClick={() => handleDescargarExcelPorPagar()}
                    className="px-4 py-2.5 rounded-xl bg-gradient-to-r from-[#0c2b45] to-indigo-700 hover:opacity-95 text-white text-xs font-bold inline-flex items-center gap-2 cursor-pointer disabled:opacity-50"
                  >
                    <Download className="h-4 w-4" />
                    <span>
                      {descargandoExcel
                        ? 'Generando .xlsx...'
                        : `Descargar Excel ${
                            filtroNominaId !== null
                              ? `Lote #${filtroNominaId}`
                              : filtroTipoPago === 'TODOS'
                              ? 'Por Pagar'
                              : filtroTipoPago === 'BENEFICIO'
                              ? 'Solo Beneficios'
                              : filtroTipoPago === 'REEMBOLSO'
                              ? 'Solo Reembolsos'
                              : 'Solo Masivos'
                          } (${pagosPendientes?.total_pendientes ?? 0})`}
                    </span>
                  </button>
                  {filtroNominaId === null && filtroTipoPago === 'TODOS' && (
                    <>
                      {(pagosPendientes?.total_masivos ?? 0) > 0 && (
                        <button
                          type="button"
                          disabled={descargandoExcel}
                          onClick={() => handleDescargarExcelPorPagar('MASIVO')}
                          className="px-3 py-2 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 text-xs font-semibold cursor-pointer disabled:opacity-50"
                        >
                          Solo Masivos ({pagosPendientes?.total_masivos})
                        </button>
                      )}
                      {(pagosPendientes?.total_beneficios_ind ?? 0) > 0 && (
                        <button
                          type="button"
                          disabled={descargandoExcel}
                          onClick={() => handleDescargarExcelPorPagar('BENEFICIO')}
                          className="px-3 py-2 rounded-xl bg-sky-50 hover:bg-sky-100 text-[#006799] border border-sky-200 text-xs font-semibold cursor-pointer disabled:opacity-50"
                        >
                          Solo Beneficios Ind. ({pagosPendientes?.total_beneficios_ind})
                        </button>
                      )}
                      {(pagosPendientes?.total_reembolsos ?? 0) > 0 && (
                        <button
                          type="button"
                          disabled={descargandoExcel}
                          onClick={() => handleDescargarExcelPorPagar('REEMBOLSO')}
                          className="px-3 py-2 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-[#166534] border border-emerald-200 text-xs font-semibold cursor-pointer disabled:opacity-50"
                        >
                          Solo Reembolsos ({pagosPendientes?.total_reembolsos})
                        </button>
                      )}
                    </>
                  )}
                </div>
              </div>

              {/* Paso 2: Subir */}
              <div className="card-modern p-5 space-y-3 border border-emerald-100">
                <div>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-[#166534] border border-emerald-200">
                    PASO 2 • VALIDAR Y LIQUIDAR PAGOS
                  </span>
                  <h3 className="text-sm font-bold text-slate-900 mt-1.5">
                    Subir Excel Actualizado (.xlsx)
                  </h3>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">
                      Archivo Excel modificado
                    </label>
                    <label className="w-full px-3 py-2 rounded-xl bg-slate-50 border border-dashed border-slate-300 hover:border-emerald-500 text-slate-700 font-medium cursor-pointer flex items-center gap-2 truncate">
                      <Upload className="h-4 w-4 text-emerald-700 shrink-0" />
                      <span className="truncate">
                        {archivoPagos ? archivoPagos.name : 'Elegir .xlsx o .csv...'}
                      </span>
                      <input
                        type="file"
                        accept=".xlsx,.csv"
                        onChange={(e) => {
                          const f = e.target.files?.[0] || null;
                          setArchivoPagos(f);
                        }}
                        className="hidden"
                      />
                    </label>
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">
                      Referencia Comprobante Lote (opcional)
                    </label>
                    <input
                      type="text"
                      placeholder="Ej: Nomina-Banco-16-12"
                      value={referenciaLotePagos}
                      onChange={(e) => setReferenciaLotePagos(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:outline-none focus:ring-2 focus:ring-emerald-600"
                    />
                  </div>
                </div>
                <div className="pt-1 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-500">
                    Las filas marcadas <strong>PAGADO</strong> pasan a Pagado también en la cuenta de cada socio.
                  </span>
                  <button
                    type="button"
                    disabled={importandoExcel || !archivoPagos}
                    onClick={handleImportarExcelPorPagar}
                    className="px-4 py-2.5 rounded-xl bg-gradient-to-r from-[#166534] to-emerald-600 hover:opacity-95 text-white text-xs font-bold inline-flex items-center gap-2 cursor-pointer disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    <span>{importandoExcel ? 'Procesando Pagos...' : 'Procesar Pagos desde Excel'}</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Bloque C: Apartado Masivo — Nóminas Masivas de Bonos (Invierno / Navidad) */}
          <div className="card-modern overflow-hidden border border-indigo-200/70">
            <div className="p-5 sm:px-6 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3 bg-indigo-50/35">
              <div className="flex items-start gap-3">
                <div className="h-9 w-9 rounded-xl bg-indigo-100 text-indigo-700 flex items-center justify-center shrink-0 mt-0.5">
                  <Building2 className="h-4 w-4" />
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-bold text-slate-900">
                      Apartado Masivo: Nóminas de Bonos (Invierno / Navidad)
                    </h3>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-[#166534] border border-emerald-200">
                      100% Transferencia Bancaria
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-800 tabular-nums">
                      {nominasPendientes.length} lote(s) activo(s)
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Descarga aquí directamente el Excel (.xlsx) editable por lote masivo (con Banco, N° Cuenta y selector PAGADO / REBOTADO / POR_PAGAR).
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    setFiltroTipoPago('MASIVO');
                    setVistaTablaPagos('liquidados');
                  }}
                  className="px-3 py-2 rounded-xl bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 text-xs font-bold inline-flex items-center gap-1.5 cursor-pointer transition"
                  title="Ver socios pagados en lotes masivos (incluidos cerrados) para corregir o revertir errores"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>Ver Pagados / Corregir Error</span>
                </button>
                <Link
                  href="/beneficios"
                  className="px-3.5 py-2 rounded-xl bg-white hover:bg-indigo-50 text-indigo-700 border border-indigo-200 text-xs font-bold shrink-0 transition"
                >
                  + Emitir Nueva Nómina en Beneficios →
                </Link>
              </div>
            </div>

            {nominasPendientes.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">
                No hay nóminas masivas pendientes o en pago parcial en este momento. Cuando generes Bono de Invierno o Navidad en Beneficios Sociales aparecerá aquí para descargar su Excel `.xlsx`.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                      <th className="py-3 px-4">Lote / Bono</th>
                      <th className="py-3 px-4">Período</th>
                      <th className="py-3 px-4">Avance de Pago</th>
                      <th className="py-3 px-4 text-right">Monto c/u</th>
                      <th className="py-3 px-4 text-right">Saldo Pendiente</th>
                      <th className="py-3 px-4 text-right">Acciones Masivas</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {nominasPendientes.map((n) => {
                      const totalSocios = n.total_socios_beneficiados || 0;
                      const pagados = n.socios_pagados ?? 0;
                      const pendientes = n.socios_pendientes ?? totalSocios;
                      const rebotados = n.socios_rebotados ?? 0;
                      const montoPendiente = n.monto_pendiente_clp ?? n.monto_total_liquidado;
                      const pctAvance =
                        totalSocios > 0 ? Math.round((pagados / totalSocios) * 100) : 0;
                      const filtradoAqui = filtroNominaId === n.nomina_id;

                      return (
                        <tr
                          key={n.nomina_id}
                          className={filtradoAqui ? 'bg-indigo-50/50' : 'hover:bg-slate-50/70'}
                        >
                          <td className="py-3 px-4">
                            <div className="font-mono font-bold text-indigo-900">{n.codigo}</div>
                            <div className="text-slate-700 font-medium">{n.titulo}</div>
                          </td>
                          <td className="py-3 px-4 text-slate-700">{n.periodo}</td>
                          <td className="py-3 px-4 min-w-[180px]">
                            <div className="flex items-center justify-between text-[11px] tabular-nums mb-1">
                              <span className="font-semibold text-slate-700">
                                {pagados} / {totalSocios} pagado(s)
                              </span>
                              <span className="font-bold text-indigo-700">{pctAvance}%</span>
                            </div>
                            <div className="h-1.5 w-full rounded-full bg-slate-200 overflow-hidden">
                              <div
                                className="h-full bg-emerald-600 transition-all"
                                style={{ width: `${pctAvance}%` }}
                              />
                            </div>
                            <div className="text-[10px] text-slate-500 mt-1 tabular-nums">
                              {pendientes} por pagar
                              {rebotados > 0 && (
                                <span className="ml-1.5 text-rose-700 font-bold">
                                  ({rebotados} rebotado(s))
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="py-3 px-4 text-right tabular-nums text-slate-700">
                            {formatClp(n.monto_unitario)}
                          </td>
                          <td className="py-3 px-4 text-right font-extrabold text-[#0c2b45] tabular-nums">
                            {formatClp(montoPendiente)}
                            {montoPendiente !== n.monto_total_liquidado && (
                              <div className="text-[10px] font-normal text-slate-400">
                                de {formatClp(n.monto_total_liquidado)}
                              </div>
                            )}
                          </td>
                          <td className="py-3 px-4 text-right">
                            <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  if (filtradoAqui) {
                                    setFiltroNominaId(null);
                                    setFiltroTipoPago('TODOS');
                                  } else {
                                    setFiltroNominaId(n.nomina_id);
                                    setFiltroTipoPago('MASIVO');
                                  }
                                }}
                                className={`px-2.5 py-1.5 rounded-lg border font-semibold cursor-pointer transition ${
                                  filtradoAqui
                                    ? 'bg-indigo-600 text-white border-indigo-600'
                                    : 'bg-white hover:bg-indigo-50 text-indigo-700 border-indigo-200'
                                }`}
                              >
                                {filtradoAqui ? 'Quitando Filtro ✓' : 'Filtrar Lote Aquí'}
                              </button>
                              <button
                                type="button"
                                disabled={descargandoExcel}
                                onClick={() => handleDescargarExcelPorPagar('MASIVO', n.nomina_id)}
                                className="px-3 py-1.5 rounded-lg bg-[#0c2b45] hover:bg-indigo-700 text-white font-bold inline-flex items-center gap-1 cursor-pointer disabled:opacity-50"
                                title="Descargar Excel (.xlsx) editable solo de este lote masivo"
                              >
                                <Download className="h-3.5 w-3.5" />
                                <span>Descargar Excel (.xlsx)</span>
                              </button>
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

          {/* Resultado de la Última Importación Excel */}
          {resultadoImportExcel && (
            <div className="card-modern p-5 space-y-3 border border-emerald-200 bg-emerald-50/30">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h4 className="text-sm font-bold text-slate-900">
                    Resultado Conciliación ({resultadoImportExcel.archivo_nombre})
                  </h4>
                  <p className="text-xs text-slate-600 mt-0.5 tabular-nums">
                    Leídas: <strong>{resultadoImportExcel.total_filas_leidas}</strong> • Pagadas:{' '}
                    <strong className="text-[#166534]">
                      {resultadoImportExcel.total_pagados} ({formatClp(resultadoImportExcel.monto_total_pagado)})
                    </strong>{' '}
                    • Rebotadas:{' '}
                    <strong className="text-rose-700">{resultadoImportExcel.total_rebotados}</strong> • Aún
                    pendientes:{' '}
                    <strong className="text-amber-700">
                      {resultadoImportExcel.total_aun_pendientes} (
                      {formatClp(resultadoImportExcel.monto_aun_pendiente)})
                    </strong>
                  </p>
                </div>
                {resultadoImportExcel.total_aun_pendientes > 0 && (
                  <button
                    type="button"
                    onClick={() => handleDescargarExcelPorPagar()}
                    className="px-3.5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold inline-flex items-center gap-1.5 cursor-pointer"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>
                      Descargar Nuevo Excel Solo Faltantes ({resultadoImportExcel.total_aun_pendientes})
                    </span>
                  </button>
                )}
              </div>

              {(resultadoImportExcel.nominas_cerradas.length > 0 ||
                resultadoImportExcel.nominas_parciales.length > 0) && (
                <div className="flex flex-wrap gap-2 text-[11px]">
                  {resultadoImportExcel.nominas_cerradas.map((cod) => (
                    <span
                      key={cod}
                      className="px-2.5 py-1 rounded-lg bg-emerald-100 text-[#166534] font-semibold"
                    >
                      ✓ Nómina {cod}: Cerrada 100% PAGADA
                    </span>
                  ))}
                  {resultadoImportExcel.nominas_parciales.map((cod) => (
                    <span
                      key={cod}
                      className="px-2.5 py-1 rounded-lg bg-amber-100 text-amber-800 font-semibold"
                    >
                      ⚠ Nómina {cod}: PAGO PARCIAL (quedan cuentas por pagar)
                    </span>
                  ))}
                </div>
              )}

              {resultadoImportExcel.detalles.length > 0 && (
                <div className="max-h-56 overflow-y-auto rounded-xl border border-slate-200 bg-white">
                  <table className="w-full text-left text-[11px] border-collapse">
                    <thead className="bg-slate-50 text-slate-600 font-semibold sticky top-0 border-b border-slate-200">
                      <tr>
                        <th className="py-2 px-3">ID</th>
                        <th className="py-2 px-3">Socio</th>
                        <th className="py-2 px-3">Estado Excel</th>
                        <th className="py-2 px-3 text-right">Monto</th>
                        <th className="py-2 px-3">Resultado</th>
                        <th className="py-2 px-3">Observación</th>
                        {puedeOperar && <th className="py-2 px-3 text-right">Corregir</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {resultadoImportExcel.detalles.map((d, idx) => (
                        <tr key={`${d.id_registro}-${idx}`}>
                          <td className="py-2 px-3 font-mono font-bold text-slate-700">
                            {d.id_registro}
                          </td>
                          <td className="py-2 px-3 font-semibold text-slate-900">
                            {d.socio_nombre}
                          </td>
                          <td className="py-2 px-3 font-mono text-slate-700">
                            {d.estado_recibido}
                          </td>
                          <td className="py-2 px-3 text-right font-bold tabular-nums">
                            {formatClp(d.monto_clp)}
                          </td>
                          <td className="py-2 px-3">
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                d.resultado === 'PAGADO'
                                  ? 'bg-emerald-100 text-[#166534]'
                                  : d.resultado === 'REBOTADO'
                                  ? 'bg-rose-100 text-rose-700'
                                  : d.resultado === 'OMITIDO_PROBIDAD'
                                  ? 'bg-amber-100 text-amber-800'
                                  : 'bg-slate-100 text-slate-700'
                              }`}
                            >
                              {d.resultado}
                            </span>
                          </td>
                          <td className="py-2 px-3 text-slate-600">{d.observacion || '—'}</td>
                          {puedeOperar && (
                            <td className="py-2 px-3 text-right">
                              {d.resultado === 'PAGADO' ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setPagoARevertir({
                                      id_registro: d.id_registro,
                                      socio_nombre: d.socio_nombre,
                                      monto_clp: d.monto_clp,
                                    });
                                    setMotivoReversion('');
                                  }}
                                  className="px-2 py-1 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-semibold inline-flex items-center gap-1 cursor-pointer"
                                  title="Revertir este pago erróneo a POR_PAGAR"
                                >
                                  <RotateCcw className="h-3 w-3" />
                                  <span>Revertir</span>
                                </button>
                              ) : (
                                <span className="text-slate-300">—</span>
                              )}
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* Bloque D: Tabla Viva Unificada (Por Pagar/Rebotes + Pagados para Corregir Error) */}
          <div className="card-modern overflow-hidden">
            <div className="p-5 sm:px-6 border-b border-slate-100 flex flex-col gap-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {vistaTablaPagos === 'pendientes'
                      ? 'Cuentas Pendientes de Pago y Transferencias Rebotadas'
                      : 'Historial de Pagos Liquidados (Revisión y Reversión de Errores)'}
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    {vistaTablaPagos === 'pendientes'
                      ? 'Incluye nóminas masivas de bonos, beneficios individuales por pagar y reembolsos médicos aprobados.'
                      : 'Si marcaste PAGADO por error en un Excel (incluso en lotes ya cerrados), aquí puedes revertir a ese socio específico a POR_PAGAR.'}
                  </p>
                </div>

                <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs font-semibold">
                  <button
                    type="button"
                    onClick={() => setVistaTablaPagos('pendientes')}
                    className={`px-3 py-1.5 rounded-lg cursor-pointer transition ${
                      vistaTablaPagos === 'pendientes'
                        ? 'bg-white text-[#0c2b45] shadow-2xs font-bold'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Por Pagar ({pagosPendientes?.total_pendientes ?? 0})
                  </button>
                  <button
                    type="button"
                    onClick={() => setVistaTablaPagos('liquidados')}
                    className={`px-3 py-1.5 rounded-lg cursor-pointer transition inline-flex items-center gap-1.5 ${
                      vistaTablaPagos === 'liquidados'
                        ? 'bg-white text-amber-800 shadow-2xs font-bold'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    <span>Pagados / Corregir Error ({pagosLiquidados?.total_liquidados ?? 0})</span>
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  {(['TODOS', 'MASIVO', 'BENEFICIO', 'REEMBOLSO'] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setFiltroTipoPago(t)}
                      className={`px-3 py-1.5 rounded-lg font-semibold cursor-pointer transition ${
                        filtroTipoPago === t
                          ? 'bg-[#0c2b45] text-white'
                          : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                      }`}
                    >
                      {t === 'TODOS'
                        ? 'Todos'
                        : t === 'MASIVO'
                        ? 'Masivos'
                        : t === 'BENEFICIO'
                        ? 'Beneficios'
                        : 'Reembolsos'}
                    </button>
                  ))}
                </div>
                {vistaTablaPagos === 'liquidados' && (
                  <input
                    type="text"
                    placeholder="Buscar por socio, RUN, lote o comprobante..."
                    value={busquedaLiquidados}
                    onChange={(e) => setBusquedaLiquidados(e.target.value)}
                    className="px-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50 focus:bg-white text-xs w-full sm:w-72 focus:outline-none focus:ring-2 focus:ring-amber-500"
                  />
                )}
              </div>
            </div>

            {vistaTablaPagos === 'pendientes' ? (
              cargandoPagos ? (
              <div className="p-8 text-center text-xs text-slate-500">
                Cargando cuentas pendientes de pago...
              </div>
            ) : !pagosPendientes || pagosPendientes.items.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                🎉 No hay cuentas pendientes de pago ni transferencias rebotadas bajo este filtro.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                      <th className="py-3 px-4">ID / Lote</th>
                      <th className="py-3 px-4">Beneficiario</th>
                      <th className="py-3 px-4">Banco</th>
                      <th className="py-3 px-4">N° Cuenta</th>
                      <th className="py-3 px-4">Concepto</th>
                      <th className="py-3 px-4">Fecha Aprob.</th>
                      <th className="py-3 px-4 text-right">Monto</th>
                      <th className="py-3 px-4">Estado / Observación</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {pagosPendientes.items.map((item) => (
                      <tr
                        key={item.id_registro}
                        className={
                          item.estado_pago === 'REBOTADO'
                            ? 'bg-rose-50/40 hover:bg-rose-50/70'
                            : 'hover:bg-slate-50/70'
                        }
                      >
                        <td className="py-3 px-4 tabular-nums">
                          <div className="font-mono font-bold text-slate-900">{item.id_registro}</div>
                          <div className="text-[11px] text-slate-500">{item.codigo_lote}</div>
                        </td>
                        <td className="py-3 px-4">
                          <div className="font-semibold text-slate-900">{item.socio_nombre}</div>
                          <div className="text-[11px] text-slate-500 tabular-nums">
                            {item.socio_rut} • {item.departamento}
                          </div>
                        </td>
                        <td className="py-3 px-4">
                          {item.banco_socio ? (
                            <span className="font-medium text-slate-800">{item.banco_socio}</span>
                          ) : (
                            <span className="text-amber-600 italic">Sin registrar</span>
                          )}
                        </td>
                        <td className="py-3 px-4 font-mono text-slate-700 tabular-nums">
                          {item.numero_cuenta_socio || '—'}
                        </td>
                        <td className="py-3 px-4 text-slate-700">
                          <span
                            className={`inline-block px-2 py-0.5 rounded text-[10px] font-bold mb-1 ${
                              item.origen_tipo === 'MASIVO'
                                ? 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                                : item.origen_tipo === 'BENEFICIO'
                                ? 'bg-sky-50 text-[#006799] border border-sky-200'
                                : 'bg-emerald-50 text-[#166534] border border-emerald-200'
                            }`}
                          >
                            {item.categoria_tramite ||
                              (item.origen_tipo === 'MASIVO'
                                ? 'Nómina Masiva'
                                : item.origen_tipo === 'BENEFICIO'
                                ? 'Beneficio Individual'
                                : 'Reembolso Médico')}
                          </span>
                          <div className="font-medium">{item.tipo_solicitud}</div>
                        </td>
                        <td className="py-3 px-4 tabular-nums text-slate-600">
                          {item.fecha_aprobacion || '—'}
                        </td>
                        <td className="py-3 px-4 text-right font-bold text-slate-900 tabular-nums">
                          {formatClp(item.monto_clp)}
                        </td>
                        <td className="py-3 px-4">
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold ${
                              item.estado_pago === 'REBOTADO'
                                ? 'bg-rose-100 text-rose-700 border border-rose-200'
                                : 'bg-amber-50 text-amber-800 border border-amber-200'
                            }`}
                          >
                            {item.estado_pago === 'REBOTADO' ? 'REBOTADO (Reintentar)' : 'POR PAGAR'}
                          </span>
                          {item.observacion_pago && (
                            <div className="text-[11px] text-rose-700 mt-1 max-w-xs">
                              {item.observacion_pago}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
            ) : cargandoLiquidados ? (
              <div className="p-8 text-center text-xs text-slate-500">
                Cargando historial de pagos liquidados...
              </div>
            ) : !pagosLiquidados || pagosLiquidados.items.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No hay pagos liquidados registrados bajo este filtro.
              </div>
            ) : (
              (() => {
                const q = busquedaLiquidados.trim().toLowerCase();
                const itemsFiltrados = q
                  ? pagosLiquidados.items.filter(
                      (it) =>
                        it.socio_nombre.toLowerCase().includes(q) ||
                        it.socio_rut.toLowerCase().includes(q) ||
                        it.codigo_lote.toLowerCase().includes(q) ||
                        it.id_registro.toLowerCase().includes(q) ||
                        (it.nro_comprobante_banco || '').toLowerCase().includes(q)
                    )
                  : pagosLiquidados.items;

                if (itemsFiltrados.length === 0) {
                  return (
                    <div className="p-8 text-center text-xs text-slate-500">
                      Ningún pago liquidado coincide con &ldquo;{busquedaLiquidados}&rdquo;.
                    </div>
                  );
                }

                return (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="border-b border-slate-100 bg-slate-50/80 text-slate-600 font-semibold">
                          <th className="py-3 px-4">ID / Lote</th>
                          <th className="py-3 px-4">Beneficiario</th>
                          <th className="py-3 px-4">Banco</th>
                          <th className="py-3 px-4">N° Cuenta</th>
                          <th className="py-3 px-4">Concepto</th>
                          <th className="py-3 px-4">Comprobante / Fecha</th>
                          <th className="py-3 px-4 text-right">Monto</th>
                          {puedeOperar && <th className="py-3 px-4 text-right">Acción</th>}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {itemsFiltrados.map((item) => (
                          <tr key={item.id_registro} className="hover:bg-amber-50/30">
                            <td className="py-3 px-4 tabular-nums">
                              <div className="font-mono font-bold text-slate-900">
                                {item.id_registro}
                              </div>
                              <div className="text-[11px] text-slate-500">{item.codigo_lote}</div>
                            </td>
                            <td className="py-3 px-4">
                              <div className="font-semibold text-slate-900">
                                {item.socio_nombre}
                              </div>
                              <div className="text-[11px] text-slate-500 tabular-nums">
                                {item.socio_rut} • {item.departamento}
                              </div>
                            </td>
                            <td className="py-3 px-4">
                              <span className="font-medium text-slate-800">
                                {item.banco_socio || 'Banco'}
                              </span>
                            </td>
                            <td className="py-3 px-4 font-mono text-slate-700 tabular-nums">
                              {item.numero_cuenta_socio || '—'}
                            </td>
                            <td className="py-3 px-4 text-slate-700">
                              <span className="inline-block px-2 py-0.5 rounded text-[10px] font-bold mb-1 bg-emerald-50 text-[#166534] border border-emerald-200">
                                {item.categoria_tramite || item.origen_tipo}
                              </span>
                              <div className="font-medium">{item.tipo_solicitud}</div>
                            </td>
                            <td className="py-3 px-4 tabular-nums text-slate-600">
                              <div className="font-mono font-semibold text-slate-800">
                                {item.nro_comprobante_banco || '—'}
                              </div>
                              <div className="text-[11px] text-slate-500">
                                {item.fecha_pago || '—'}
                              </div>
                            </td>
                            <td className="py-3 px-4 text-right font-bold text-emerald-700 tabular-nums">
                              {formatClp(item.monto_clp)}
                            </td>
                            {puedeOperar && (
                              <td className="py-3 px-4 text-right">
                                <button
                                  type="button"
                                  onClick={() => {
                                    setPagoARevertir({
                                      id_registro: item.id_registro,
                                      socio_nombre: item.socio_nombre,
                                      monto_clp: item.monto_clp,
                                      codigo_lote: item.codigo_lote,
                                    });
                                    setMotivoReversion('');
                                  }}
                                  className="px-3 py-1.5 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-semibold inline-flex items-center gap-1 cursor-pointer"
                                >
                                  <RotateCcw className="h-3.5 w-3.5" />
                                  <span>Revertir a Por Pagar</span>
                                </button>
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                );
              })()
            )}
          </div>
        </div>
      )}

      {/* Modal Moderno de Regularización de Brecha */}
      {aporteARegularizar && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Regularizar Brecha de Aporte (Cód. 47)</h3>
                <p className="text-[11px] text-sky-100 mt-0.5">
                  {aporteARegularizar.socio_nombre} ({aporteARegularizar.socio_rut})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAporteARegularizar(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <form onSubmit={handleRegularizar} className="p-6 space-y-4 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Monto Regularizado Final (CLP)
                </label>
                <input
                  type="number"
                  min={0}
                  value={montoReg}
                  onChange={(e) => setMontoReg(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799] tabular-nums"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Motivo / Respaldo de Regularización
                </label>
                <textarea
                  rows={3}
                  required
                  placeholder="Ej: Licencia médica acreditada o comprobante de transferencia directa a cuenta Bienestar..."
                  value={motivoReg}
                  onChange={(e) => setMotivoReg(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]"
                />
              </div>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setAporteARegularizar(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoReg}
                  className="px-4 py-2 rounded-xl bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {guardandoReg ? 'Guardando...' : 'Confirmar Regularización'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* [TEMPORAL_PRUEBAS] Modal de confirmación para revertir planilla 4% (quitar antes de entrega final) */}
      {planillaARevertir && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-2xl border border-amber-200 w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 bg-amber-600 text-white flex items-center justify-between">
              <div className="flex items-center gap-2">
                <RotateCcw className="h-4 w-4" />
                <div>
                  <h3 className="text-sm font-bold">Deshacer Planilla 4% (Modo Pruebas)</h3>
                  <p className="text-[11px] text-amber-100 mt-0.5">
                    {planillaARevertir.codigo} • Período {planillaARevertir.periodo}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPlanillaARevertir(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <div className="p-6 space-y-4 text-xs text-slate-700">
              <p className="leading-relaxed">
                Esta acción temporal de pruebas revertirá completamente la planilla{' '}
                <strong>{planillaARevertir.codigo}</strong>:
              </p>
              <ul className="list-disc pl-5 space-y-1 text-slate-600">
                <li>
                  Descontará <strong>{formatClp(planillaARevertir.monto_cartola_banco)}</strong> de los
                  ingresos reales del Dashboard Tesorería.
                </li>
                <li>
                  Restará el <strong>+1 mes</strong> de antigüedad a cada socio acreditado en esta planilla.
                </li>
                <li>
                  Restaurará el sueldo base anterior si aplicaste un aumento salarial desde esta planilla y
                  dejará libre el período <strong>{planillaARevertir.periodo}</strong> para volver a probarlo.
                </li>
              </ul>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setPlanillaARevertir(null)}
                  disabled={revirtiendoPlanilla}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={revirtiendoPlanilla}
                  onClick={handleRevertirPlanillaPruebas}
                  className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-semibold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>{revirtiendoPlanilla ? 'Revirtiendo...' : 'Sí, Deshacer Planilla'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal de Reversión de Pago Erróneo por Socio */}
      {pagoARevertir && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-amber-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-amber-600 to-amber-700 text-white flex items-center justify-between">
              <div className="flex items-center gap-2">
                <RotateCcw className="h-4 w-4" />
                <div>
                  <h3 className="text-sm font-bold">Revertir Pago Erróneo a Por Pagar</h3>
                  <p className="text-[11px] text-amber-100 mt-0.5">
                    {pagoARevertir.socio_nombre} ({pagoARevertir.id_registro})
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPagoARevertir(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <form onSubmit={handleRevertirPagoItem} className="p-6 space-y-4 text-xs">
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-950 space-y-1">
                <div>
                  <strong>Monto a devolver a Por Pagar:</strong>{' '}
                  <span className="font-bold tabular-nums">{formatClp(pagoARevertir.monto_clp)}</span>
                  {pagoARevertir.codigo_lote && ` • Lote ${pagoARevertir.codigo_lote}`}
                </div>
                <p className="text-[11px] text-amber-800">
                  El beneficio se quitará del historial pagado del socio y volverá a aparecer disponible para descargar en el Excel `.xlsx`. Si el lote estaba cerrado, se reabrirá automáticamente.
                </p>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Motivo de la corrección (obligatorio para Auditoría)
                </label>
                <textarea
                  rows={3}
                  required
                  minLength={5}
                  placeholder="Ej: Marcado PAGADO por error en Excel; transferencia no realizada."
                  value={motivoReversion}
                  onChange={(e) => setMotivoReversion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-amber-600"
                />
              </div>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setPagoARevertir(null)}
                  disabled={revirtiendoPago}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={revirtiendoPago || motivoReversion.trim().length < 5}
                  className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-semibold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>{revirtiendoPago ? 'Revirtiendo...' : 'Confirmar Reversión'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
