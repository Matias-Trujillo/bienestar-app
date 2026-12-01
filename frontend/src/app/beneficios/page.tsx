'use client';

import React, { useState, useEffect, useMemo } from 'react';
import { Scale } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { fetchFromApi, subirArchivoApi } from '@/lib/api';
import { formatCurrency, getErrorMessage } from '@/lib/utils';
import {
  BonoCatalogoItem,
  CatalogoBeneficios,
  SolicitudBeneficio,
  SimularNominaResponse,
  SimularNominaItem,
  ExportarTesoreriaData,
  EjecutarNominaResponse,
  FormPostulacionBono,
  FormAsignacionDirecta,
  FormValidacionBono,
} from '@/types';
import { CheckCircleIcon, AlertTriangleIcon } from '@/components/beneficios/Icons';
import { BeneficiosHeader } from '@/components/beneficios/BeneficiosHeader';
import { BeneficiosNavTabs, BeneficiosTab } from '@/components/beneficios/BeneficiosNavTabs';
import { CatalogoBonos } from '@/components/beneficios/CatalogoBonos';
import { HojaBeneficiosTable } from '@/components/beneficios/HojaBeneficiosTable';
import { GestionDirectivaTable } from '@/components/beneficios/GestionDirectivaTable';
import { LiquidacionMasivaPanel } from '@/components/beneficios/LiquidacionMasivaPanel';
import { ModalesBeneficios } from '@/components/beneficios/ModalesBeneficios';
import { BeneficioAsistidoPanel } from '@/components/beneficios/BeneficioAsistidoPanel';

export default function BeneficiosPage() {
  const { user, token, isAdminView, viewMode } = useAuth();

  const authHeaders = useMemo((): Record<string, string> => {
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, [token]);

  // Estados principales
  const [activeTab, setActiveTab] = useState<BeneficiosTab>('catalogo');
  const [catalogo, setCatalogo] = useState<CatalogoBeneficios | null>(null);
  const [solicitudes, setSolicitudes] = useState<SolicitudBeneficio[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Modales
  const [modalPostularBono, setModalPostularBono] = useState<BonoCatalogoItem | null>(null);
  const [archivoPostulacion, setArchivoPostulacion] = useState<File | null>(null);
  const [modalAsignacionDirecta, setModalAsignacionDirecta] = useState<boolean>(false);
  const [modalConfigBaseG15, setModalConfigBaseG15] = useState<boolean>(false);
  const [modalValidarSolicitud, setModalValidarSolicitud] = useState<SolicitudBeneficio | null>(null);
  const [modalVisorDoc, setModalVisorDoc] = useState<{ titulo: string; tipo: string; num?: string; url?: string; detalle?: string } | null>(null);
  const [modalExportarTesoreria, setModalExportarTesoreria] = useState<ExportarTesoreriaData | null>(null);
  const [showCarenciaBonoModal, setShowCarenciaBonoModal] = useState<boolean>(false);

  // Formularios
  const [formPostulacion, setFormPostulacion] = useState<FormPostulacionBono>({
    motivo: '',
    documento_tipo: '',
    documento_nombre: '',
    decreto_numero: '',
    decreto_fecha: '',
    dias_habiles_feriado: 15,
    nombre_beneficiario: '',
    rut_beneficiario: '',
    institucion_educacional: '',
    nivel_educacional: 'Básica',
    edad_estudiante: 10,
  });

  const [formAsigDirecta, setFormAsigDirecta] = useState<FormAsignacionDirecta>({
    socio_id: 7,
    decreto_numero: 'DEC-ALC-1042/2026',
    decreto_fecha: '2026-02-01',
    dias_habiles_feriado: 15,
    documento_nombre: 'Decreto_Alcaldicio_FeriadoLegal_2026.pdf',
    observaciones: 'Cumple con feriado legal continuo superior a 10 días hábiles. Asignación directa.',
    metodo_pago: 'Cheque',
    numero_cheque: 'CHQ-885102',
    banco: 'BancoEstado',
  });

  const [formValidacion, setFormValidacion] = useState<FormValidacionBono>({
    accion: 'APROBAR' as 'APROBAR' | 'RECHAZAR' | 'LIQUIDAR',
    motivo_rechazo: '',
    observaciones: '',
    metodo_pago: 'Cheque',
    numero_cheque: '',
    banco: 'BancoEstado',
  });

  // Estados nómina masiva
  const [tipoBonoMasivo, setTipoBonoMasivo] = useState<'invierno' | 'navidad'>('invierno');
  const [porcentajeNavidad, setPorcentajeNavidad] = useState<number>(12.5);
  const [decretoMarco, setDecretoMarco] = useState<string>('DEC-ALC-774/2026 (Decreto Marco Bono Invierno)');
  const [actaDirectorio, setActaDirectorio] = useState<string>('Acta Directorio N° 05/2026');
  const [simulacionResult, setSimulacionResult] = useState<SimularNominaResponse | null>(null);
  const [isSimulando, setIsSimulando] = useState<boolean>(false);
  const [isEjecutando, setIsEjecutando] = useState<boolean>(false);
  const [baseG15Nueva, setBaseG15Nueva] = useState<number>(750000);

  const esDirectivaOAdmin = useMemo(() => {
    if (!user || !isAdminView) return false;
    return (
      user.isSuperuser ||
      ['admin', 'presidente', 'secretario', 'tesorero', 'superusuario', 'auditor'].includes(user.rol)
    );
  }, [user, isAdminView]);

  useEffect(() => {
    setSuccessMsg(null);
    setErrorMsg(null);
    if (esDirectivaOAdmin && (activeTab === 'catalogo' || activeTab === 'hoja_socio')) {
      setActiveTab('asistencia_socio');
    } else if (
      !esDirectivaOAdmin &&
      (activeTab === 'asistencia_socio' ||
        activeTab === 'gestion_directiva' ||
        activeTab === 'liquidacion_masiva')
    ) {
      setActiveTab('catalogo');
    }
  }, [esDirectivaOAdmin, activeTab, viewMode]);

  const cargarDatos = async () => {
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const modoQuery = esDirectivaOAdmin ? '?modo=admin' : '?modo=socio';
      const [catRes, solRes] = await Promise.all([
        fetchFromApi<CatalogoBeneficios>('/beneficios/catalogo'),
        fetchFromApi<SolicitudBeneficio[]>(`/beneficios/solicitudes${modoQuery}`, { headers: authHeaders }),
      ]);
      setCatalogo(catRes);
      setSolicitudes(solRes);
      setBaseG15Nueva(catRes.sueldo_base_grado_15);

      if (esDirectivaOAdmin && token) {
        try {
          const paramsRes = await fetchFromApi<{ sueldo_base_grado_15: number; bono_navidad_porcentaje: number }>('/beneficios/parametros', { headers: authHeaders });
          if (paramsRes.bono_navidad_porcentaje) {
            setPorcentajeNavidad(paramsRes.bono_navidad_porcentaje);
          }
        } catch (_err: unknown) {}
      }
    } catch (err: unknown) {
      console.error('Error al cargar datos:', err);
      setErrorMsg(getErrorMessage(err) || 'Error al conectar con el servidor.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    cargarDatos();
  }, [token, esDirectivaOAdmin, viewMode]);

  // Handlers de formularios
  const handlePostular = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!modalPostularBono) return;
    setErrorMsg(null);
    setSuccessMsg(null);

    if (!archivoPostulacion) {
      setErrorMsg('Debe adjuntar el documento de respaldo (PDF, JPG, PNG o WebP) desde su equipo.');
      return;
    }

    try {
      const payload = {
        tipo_bono: modalPostularBono.id,
        motivo: formPostulacion.motivo || `Postulación a ${modalPostularBono.nombre}`,
        documento_tipo: formPostulacion.documento_tipo || modalPostularBono.documentacion_requerida,
        documento_nombre: archivoPostulacion.name,
        decreto_numero: formPostulacion.decreto_numero || undefined,
        decreto_fecha: formPostulacion.decreto_fecha || undefined,
        dias_habiles_feriado: modalPostularBono.id === 'vacaciones' ? formPostulacion.dias_habiles_feriado : undefined,
        nombre_beneficiario: formPostulacion.nombre_beneficiario || undefined,
        rut_beneficiario: formPostulacion.rut_beneficiario || undefined,
        institucion_educacional: formPostulacion.institucion_educacional || undefined,
        nivel_educacional: formPostulacion.nivel_educacional || undefined,
        edad_estudiante: modalPostularBono.id === 'escolaridad' ? formPostulacion.edad_estudiante : undefined,
      };

      const resp = await fetchFromApi<SolicitudBeneficio>('/beneficios/postular', {
        method: 'POST',
        headers: authHeaders,
        body: JSON.stringify(payload),
      });

      // Subir el archivo real al servidor y vincular su URL en la base de datos
      const formData = new FormData();
      formData.append('archivo', archivoPostulacion);
      await subirArchivoApi<SolicitudBeneficio>(`/beneficios/solicitudes/${resp.id}/documento`, formData);

      setSuccessMsg(`¡Postulación a "${resp.titulo_bono}" ingresada con documento adjunto! Monto calculado: ${formatCurrency(resp.monto_calculado)}.`);
      setModalPostularBono(null);
      setArchivoPostulacion(null);
      await cargarDatos();
      setActiveTab('hoja_socio');

      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('solicitudes-updated'));
        try {
          if ('BroadcastChannel' in window) {
            const bc = new BroadcastChannel('bienestar_alertas_channel');
            bc.postMessage({
              type: 'SOLICITUD_CREADA',
              modulo: 'beneficios',
              folio: `Bono #${resp.id}`,
            });
            bc.close();
          }
        } catch {}
      }
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al procesar la postulación.');
    }
  };

  const handleAsignacionDirecta = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setSuccessMsg(null);

    try {
      const resp = await fetchFromApi<SolicitudBeneficio>('/beneficios/asignacion-directa-vacaciones', {
        method: 'POST',
        headers: authHeaders,
        body: JSON.stringify(formAsigDirecta),
      });

      setSuccessMsg(
        `¡Bono de Vacaciones asignado directamente a ${resp.socio_nombre}! Decreto N° ${resp.decreto_numero} (${resp.dias_habiles_feriado} días hábiles) - Monto: ${formatCurrency(resp.monto_calculado)}.`
      );
      setModalAsignacionDirecta(false);
      await cargarDatos();

      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('solicitudes-updated'));
        try {
          if ('BroadcastChannel' in window) {
            const bc = new BroadcastChannel('bienestar_alertas_channel');
            bc.postMessage({
              type: 'SOLICITUD_CREADA',
              modulo: 'beneficios',
              folio: `Bono Vacaciones #${resp.id}`,
            });
            bc.close();
          }
        } catch {}
      }
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al procesar la asignación directa.');
    }
  };

  const handleValidarSolicitud = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!modalValidarSolicitud) return;
    setErrorMsg(null);
    setSuccessMsg(null);

    try {
      const resp = await fetchFromApi<SolicitudBeneficio>(`/beneficios/solicitudes/${modalValidarSolicitud.id}/validar`, {
        method: 'PATCH',
        headers: authHeaders,
        body: JSON.stringify(formValidacion),
      });

      setSuccessMsg(`Solicitud #${resp.id} actualizada a estado "${resp.estado}" correctamente.`);
      const respId = resp.id;
      const respEstado = resp.estado;
      setModalValidarSolicitud(null);
      await cargarDatos();

      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('solicitudes-updated'));
        try {
          if ('BroadcastChannel' in window) {
            const bc = new BroadcastChannel('bienestar_alertas_channel');
            bc.postMessage({
              type: 'SOLICITUD_APROBADA',
              modulo: 'beneficios',
              folio: `Bono #${respId}`,
              accion: respEstado,
            });
            bc.close();
          }
        } catch {}
      }
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al actualizar la solicitud.');
    }
  };

  const handleSimularNomina = async (tipo: 'invierno' | 'navidad') => {
    setIsSimulando(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const periodo = tipo === 'invierno' ? 'Julio 2026' : 'Diciembre 2026';
      const dec = tipo === 'invierno' ? 'DEC-ALC-774/2026 (Bono Invierno Municipal)' : 'DEC-ALC-1290/2026 (Acuerdo Presupuestario Navidad)';
      setDecretoMarco(dec);

      const payload = {
        tipo_bono: tipo,
        periodo,
        porcentaje: tipo === 'navidad' ? porcentajeNavidad : 15.0,
        decreto_marco: dec,
      };

      const resp = await fetchFromApi<SimularNominaResponse>('/beneficios/nominas/simular', {
        method: 'POST',
        headers: authHeaders,
        body: JSON.stringify(payload),
      });

      setSimulacionResult(resp);
      setSuccessMsg(
        `Simulación exitosa: ${resp.total_socios_beneficiados} socios cumplen requisito de permanencia (>= 6 meses). Monto total: ${formatCurrency(resp.monto_total_requerido)}.`
      );
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al simular la nómina masiva.');
    } finally {
      setIsSimulando(false);
    }
  };

  const handleEjecutarNomina = async () => {
    if (!simulacionResult) return;
    setIsEjecutando(true);
    setErrorMsg(null);
    setSuccessMsg(null);

    try {
      const payload = {
        tipo_bono: simulacionResult.tipo_bono,
        titulo: simulacionResult.titulo,
        periodo: simulacionResult.periodo,
        porcentaje: simulacionResult.porcentaje_aplicado,
        decreto_marco: decretoMarco,
        acuerdo_directorio_acta: actaDirectorio,
        banco_emisor: 'BancoEstado',
        detalles: simulacionResult.items,
      };

      const resp = await fetchFromApi<EjecutarNominaResponse>('/beneficios/nominas/ejecutar', {
        method: 'POST',
        headers: authHeaders,
        body: JSON.stringify(payload),
      });

      setSuccessMsg(resp.mensaje || '¡Nómina formalizada y cheques asignados con éxito!');
      setModalExportarTesoreria({
        titulo: simulacionResult.titulo,
        periodo: simulacionResult.periodo,
        items: simulacionResult.items.filter((i) => i.cumple_antiguedad),
        totalMonto: simulacionResult.monto_total_requerido,
        decreto: decretoMarco,
      });
      setSimulacionResult(null);
      await cargarDatos();
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al formalizar la nómina masiva.');
    } finally {
      setIsEjecutando(false);
    }
  };

  const handleSubirPlanillaCSV = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    setSuccessMsg(null);

    try {
      const formData = new FormData();
      formData.append('file', file);

      const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1';
      const res = await fetch(`${API_URL}/beneficios/cargar-planilla-csv`, {
        method: 'POST',
        headers: authHeaders,
        body: formData,
      });

      if (!res.ok) {
        const errorText = await res.text();
        throw new Error(errorText || 'Error al procesar la planilla.');
      }

      const items: SimularNominaItem[] = await res.json();
      const beneficiados = items.filter((i) => i.cumple_antiguedad);
      const baseG15 = catalogo?.sueldo_base_grado_15 || 750000;
      const montoTot = beneficiados.reduce((acc, i) => acc + i.monto, 0);

      setSimulacionResult({
        tipo_bono: tipoBonoMasivo,
        titulo: `Nómina Cargada desde Planilla (${file.name})`,
        periodo: 'Período Activo 2026',
        porcentaje_aplicado: 15.0,
        sueldo_base_utilizado: baseG15,
        monto_unitario: Math.round(baseG15 * 0.15),
        total_socios_evaluados: items.length,
        total_socios_beneficiados: beneficiados.length,
        total_socios_excluidos: items.length - beneficiados.length,
        monto_total_requerido: montoTot,
        decreto_marco: 'DEC-ALC-PLANILLA/2026',
        items,
      });

      setSuccessMsg(`Planilla procesada con éxito: ${items.length} filas analizadas, ${beneficiados.length} habilitadas para liquidación.`);
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al procesar el archivo CSV.');
    }
  };

  const handleGuardarBaseG15 = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await fetchFromApi('/beneficios/parametros', {
        method: 'PUT',
        headers: authHeaders,
        body: JSON.stringify({
          clave: 'SUELDO_BASE_GRADO_15',
          valor: String(baseG15Nueva),
          descripcion: 'Sueldo imponible de referencia Grado 15 (CLP)',
        }),
      });
      setSuccessMsg(`Base Grado 15 actualizada a ${formatCurrency(baseG15Nueva)}. Los montos de todos los bonos se recalcularon automáticamente.`);
      setModalConfigBaseG15(false);
      await cargarDatos();
    } catch (err: unknown) {
      setErrorMsg(getErrorMessage(err) || 'Error al actualizar parámetro.');
    }
  };

  const handleDescargarPlantillaCSV = () => {
    const csvContent =
      'RUN,Nombres,Apellidos,Decreto,FechaDecreto\n' +
      '15.489.123-4,Carlos,Valenzuela Morales,DEC-ALC-774/2026,2026-07-20\n' +
      '18.765.432-7,Javiera,Herrera Tapia,DEC-ALC-774/2026,2026-07-20\n' +
      '12.345.678-5,María Elena,Soto Pérez,DEC-ALC-774/2026,2026-07-20\n' +
      '13.456.789-9,Patricia,Fuentes Rojas,DEC-ALC-774/2026,2026-07-20\n' +
      '19.876.543-0,Felipe,Morales Sandoval,DEC-ALC-774/2026,2026-07-20\n';

    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', 'Plantilla_Nomina_Bonos_Peralillo.csv');
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const antiguedadMesesActual = user?.mesesAntiguedad ?? 0;
  const cumpleRequisito6Meses = antiguedadMesesActual >= 6;

  return (
    <div className="space-y-6 animate-fade-in pb-12">
      {/* 1. Header Institucional & Parámetros Modular */}
      <BeneficiosHeader
        catalogo={catalogo}
        user={user}
        cumpleRequisito6Meses={cumpleRequisito6Meses}
        esDirectivaOAdmin={esDirectivaOAdmin}
        onOpenConfigBaseG15={() => setModalConfigBaseG15(true)}
      />

      {/* Alertas */}
      {successMsg && (
        <div className="p-4 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-900 flex items-center justify-between shadow-sm animate-fade-in">
          <div className="flex items-center gap-3">
            <CheckCircleIcon className="w-5 h-5 text-emerald-600 flex-shrink-0" />
            <p className="text-sm font-semibold">{successMsg}</p>
          </div>
          <button onClick={() => setSuccessMsg(null)} className="text-emerald-700 hover:text-emerald-900 font-bold p-1">
            ✕
          </button>
        </div>
      )}

      {errorMsg && (
        <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-900 flex items-center justify-between shadow-sm animate-fade-in">
          <div className="flex items-center gap-3">
            <AlertTriangleIcon className="w-5 h-5 text-rose-600 flex-shrink-0" />
            <p className="text-sm font-semibold">{errorMsg}</p>
          </div>
          <button onClick={() => setErrorMsg(null)} className="text-rose-700 hover:text-rose-900 font-bold p-1">
            ✕
          </button>
        </div>
      )}

      {/* 2. Barra de Navegación por Pestañas Modular */}
      <BeneficiosNavTabs
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        esDirectivaOAdmin={esDirectivaOAdmin}
        totalSolicitudes={solicitudes.length}
        isLoading={isLoading}
        onRefresh={cargarDatos}
        onOpenAsignacionDirecta={() => setModalAsignacionDirecta(true)}
      />

      {/* 3. Componentes Modulares por Pestaña */}
      {activeTab === 'asistencia_socio' && esDirectivaOAdmin && (
        <BeneficioAsistidoPanel
          catalogo={catalogo}
          onPostulacionCreada={() => {
            cargarDatos();
            if (typeof window !== 'undefined') {
              window.dispatchEvent(new Event('solicitudes-updated'));
              try {
                if ('BroadcastChannel' in window) {
                  const bc = new BroadcastChannel('bienestar_alertas_channel');
                  bc.postMessage({ type: 'SOLICITUD_CREADA', modulo: 'beneficios' });
                  bc.close();
                }
              } catch {}
            }
          }}
          onIrAGestionDirectiva={() => setActiveTab('gestion_directiva')}
        />
      )}

      {activeTab === 'catalogo' && !esDirectivaOAdmin && (
        <CatalogoBonos
          catalogo={catalogo}
          cumpleRequisito6Meses={cumpleRequisito6Meses}
          esDirectivaOAdmin={esDirectivaOAdmin}
          onPostular={(bono) => {
            if (!cumpleRequisito6Meses && !esDirectivaOAdmin) {
              setShowCarenciaBonoModal(true);
              return;
            }
            setModalPostularBono(bono);
            setFormPostulacion((p) => ({
              ...p,
              documento_tipo: bono.documentacion_requerida,
              motivo: `Postulación a ${bono.nombre}`,
            }));
          }}
          onAsignacionDirecta={() => setModalAsignacionDirecta(true)}
          onError={(msg) => {
            if (!cumpleRequisito6Meses && !esDirectivaOAdmin) {
              setShowCarenciaBonoModal(true);
            } else {
              setErrorMsg(msg);
            }
          }}
        />
      )}

      {activeTab === 'hoja_socio' && !esDirectivaOAdmin && (
        <HojaBeneficiosTable
          solicitudes={solicitudes}
          nombreCompleto={user?.nombreCompleto}
          onNuevaPostulacion={() => setActiveTab('catalogo')}
          onVerDocumento={(doc) => setModalVisorDoc(doc)}
        />
      )}

      {activeTab === 'gestion_directiva' && esDirectivaOAdmin && (
        <GestionDirectivaTable
          solicitudes={solicitudes}
          onAsignacionDirecta={() => setModalAsignacionDirecta(true)}
          onResolverSolicitud={(sol) => {
            setModalValidarSolicitud(sol);
            setFormValidacion({
              accion: sol.estado === 'PENDIENTE' ? 'APROBAR' : 'LIQUIDAR',
              motivo_rechazo: '',
              observaciones: sol.observaciones_admin || '',
              metodo_pago: 'Cheque',
              numero_cheque: `CHQ-${880000 + sol.id}`,
              banco: 'BancoEstado',
            });
          }}
          onVerDocumento={(doc) => setModalVisorDoc(doc)}
        />
      )}

      {activeTab === 'liquidacion_masiva' && esDirectivaOAdmin && (
        <LiquidacionMasivaPanel
          tipoBonoMasivo={tipoBonoMasivo}
          setTipoBonoMasivo={setTipoBonoMasivo}
          porcentajeNavidad={porcentajeNavidad}
          setPorcentajeNavidad={setPorcentajeNavidad}
          decretoMarco={decretoMarco}
          setDecretoMarco={setDecretoMarco}
          actaDirectorio={actaDirectorio}
          setActaDirectorio={setActaDirectorio}
          simulacionResult={simulacionResult}
          setSimulacionResult={setSimulacionResult}
          isSimulando={isSimulando}
          isEjecutando={isEjecutando}
          onSimularNomina={handleSimularNomina}
          onEjecutarNomina={handleEjecutarNomina}
          onSubirPlanillaCSV={handleSubirPlanillaCSV}
          onDescargarPlantillaCSV={handleDescargarPlantillaCSV}
        />
      )}

      {/* 4. Modales Interactivos */}
      <ModalesBeneficios
        user={user}
        token={token}
        catalogo={catalogo}
        modalPostularBono={modalPostularBono}
        setModalPostularBono={(bono) => {
          setModalPostularBono(bono);
          if (!bono) setArchivoPostulacion(null);
        }}
        formPostulacion={formPostulacion}
        setFormPostulacion={setFormPostulacion}
        archivoPostulacion={archivoPostulacion}
        setArchivoPostulacion={setArchivoPostulacion}
        onPostularSubmit={handlePostular}

        modalAsignacionDirecta={modalAsignacionDirecta}
        setModalAsignacionDirecta={setModalAsignacionDirecta}
        formAsigDirecta={formAsigDirecta}
        setFormAsigDirecta={setFormAsigDirecta}
        onAsignacionDirectaSubmit={handleAsignacionDirecta}

        modalValidarSolicitud={modalValidarSolicitud}
        setModalValidarSolicitud={setModalValidarSolicitud}
        formValidacion={formValidacion}
        setFormValidacion={setFormValidacion}
        onValidarSubmit={handleValidarSolicitud}

        modalVisorDoc={modalVisorDoc}
        setModalVisorDoc={setModalVisorDoc}

        modalConfigBaseG15={modalConfigBaseG15}
        setModalConfigBaseG15={setModalConfigBaseG15}
        baseG15Nueva={baseG15Nueva}
        setBaseG15Nueva={setBaseG15Nueva}
        onGuardarBaseG15Submit={handleGuardarBaseG15}

        modalExportarTesoreria={modalExportarTesoreria}
        setModalExportarTesoreria={setModalExportarTesoreria}
      />

      {/* Modal Institucional de Carencia en Beneficios Sociales (< 6 Meses) */}
      {showCarenciaBonoModal && (
        <div className="fixed inset-0 z-[110] flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs animate-fade-in">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-amber-200 overflow-hidden animate-scale-in">
            <div className="bg-gradient-to-r from-[#0c2b45] to-[#006799] p-5 text-white flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-400 text-slate-900 flex items-center justify-center shadow-sm shrink-0">
                <Scale className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-white leading-tight">
                  Período de Carencia en Beneficios
                </h3>
                <p className="text-xs text-sky-200 mt-0.5">
                  Reglamento de Beneficios • Art. 14 Ley N° 19.754
                </p>
              </div>
            </div>

            <div className="p-5 space-y-4 text-xs text-slate-700">
              <p className="leading-relaxed">
                Estimado(a) funcionario(a) <strong className="text-slate-900">{user?.nombreCompleto || 'Socio'}</strong>:
              </p>
              <p className="leading-relaxed">
                De conformidad con el <strong>Artículo 14 del Reglamento de Bienestar</strong>, las asignaciones y bonos sociales facultativos requieren un período de permanencia mínimo de <strong>6 meses continuos de cotizaciones</strong>.
              </p>

              <div className="p-3.5 rounded-xl bg-amber-50/90 border border-amber-200 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-600 font-medium">Antigüedad registrada:</span>
                  <span className="font-extrabold text-[#b45309] font-mono">
                    {antiguedadMesesActual} mes(es) {antiguedadMesesActual === 0 ? '(Recién incorporado)' : ''}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-600 font-medium">Requisito estatutario:</span>
                  <span className="font-bold text-slate-800 font-mono">≥ 6 meses continuos</span>
                </div>
                <div className="flex items-center justify-between text-xs border-t border-amber-200/80 pt-1.5">
                  <span className="text-slate-600 font-medium">Meses para habilitación:</span>
                  <span className="font-extrabold text-amber-800 font-mono">
                    {Math.max(0, 6 - antiguedadMesesActual)} mes(es) faltante(s)
                  </span>
                </div>
              </div>

              <p className="text-[11px] text-slate-500 leading-normal">
                Su condición de socio se encuentra debidamente registrada y al día. Una vez completado este período, podrá postular a todos los bonos del catálogo con cálculo automático según el Sueldo Base de Referencia.
              </p>
            </div>

            <div className="p-4 bg-slate-50 border-t border-slate-100 flex justify-end">
              <button
                type="button"
                onClick={() => setShowCarenciaBonoModal(false)}
                className="px-5 py-2 text-xs font-bold text-white bg-gradient-to-r from-[#0c2b45] to-[#006799] hover:opacity-95 rounded-xl shadow-xs transition"
              >
                Entendido
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
