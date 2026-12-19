'use client';

// Gestión administrativa de ofertas laborales publicadas para vecinos y nuevo talento.

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Briefcase,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  ExternalLink,
  HeartHandshake,
  Loader2,
  Plus,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import {
  descargarArchivoConProgresoApi,
  fetchFromApi,
  formatBytesCompact,
} from '@/lib/api';
import { formatCurrency, getErrorMessage } from '@/lib/utils';
import { OfertaLaboralItem } from '@/components/talento/ModalTrabajaConNosotros';

interface HistorialPostulacionItem {
  id: number;
  folio: string;
  fechaIngreso: string;
  ofertaId?: number | null;
  ofertaTitulo?: string | null;
  tipoEvento: string;
  estado: string;
  cvReutilizado: boolean;
  cvFilename?: string | null;
  cvTamanoBytes?: number | null;
  tieneCv: boolean;
  rentaEsperadaClp: number;
  jornadaDeseada: string;
  modalidadDeseada: string;
}

interface PostulacionAdminItem {
  id: number;
  folio: string;
  estado: string;
  fechaIngreso: string;
  nombreCompleto: string;
  run: string;
  email: string;
  telefono: string;
  direccion?: string;
  comuna: string;
  resumenProfesional?: string;
  rentaEsperadaClp: number;
  jornadaDeseada: string;
  modalidadDeseada: string;
  poseeDiscapacidadLey21015: boolean;
  credencialRndSenadis?: string | null;
  cvFilename?: string | null;
  cvTamanoBytes?: number | null;
  tieneCv: boolean;
  ofertaId?: number | null;
  ofertaTitulo?: string | null;
  totalPostulaciones?: number;
  documentosCvCount?: number;
  historial?: HistorialPostulacionItem[];
  competencias: { id: number; nombre: string; categoria: string }[];
  educaciones?: {
    id?: number;
    institucion: string;
    titulo: string;
    nivelEducacional: string;
    estadoEstudios: string;
    anioInicio?: number | null;
    anioTermino?: number | null;
  }[];
  experiencias?: {
    id?: number;
    empresa: string;
    cargo: string;
    anioInicio?: number | null;
    anioTermino?: number | null;
    actualmenteTrabajando?: boolean;
    funciones?: string;
  }[];
  cursos?: {
    id?: number;
    nombreCurso: string;
    institucion: string;
    horas?: number | null;
    anio?: number | null;
  }[];
}

interface OfertasLaboralesAdminProps {
  token: string | null;
  onSuccessMsg: (msg: string) => void;
  canManage?: boolean;
}

export const OfertasLaboralesAdmin: React.FC<OfertasLaboralesAdminProps> = ({
  token,
  onSuccessMsg,
  canManage = true,
}) => {
  const [subTab, setSubTab] = useState<'ofertas' | 'postulaciones'>('ofertas');
  const [ofertas, setOfertas] = useState<OfertaLaboralItem[]>([]);
  const [postulaciones, setPostulaciones] = useState<PostulacionAdminItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorCarga, setErrorCarga] = useState<string | null>(null);
  const [mostrarForm, setMostrarForm] = useState(false);
  const [filtroOfertaId, setFiltroOfertaId] = useState<string>('todas');
  const [expandidoFolio, setExpandidoFolio] = useState<string | null>(null);
  const [ofertaPorEliminar, setOfertaPorEliminar] = useState<OfertaLaboralItem | null>(null);
  const [eliminandoOferta, setEliminandoOferta] = useState(false);
  const [descargaEstado, setDescargaEstado] = useState<{
    folio: string;
    accion: 'descargar' | 'ver';
    loaded: number;
    total: number;
    percent: number | null;
  } | null>(null);
  const [descargaListaFolio, setDescargaListaFolio] = useState<string | null>(null);
  const cvBlobCacheRef = useRef<Map<string, Blob>>(new Map());

  // Formulario nueva oferta
  const [titulo, setTitulo] = useState('');
  const [unidad, setUnidad] = useState('Dirección de Administración y Finanzas');
  const [descripcion, setDescripcion] = useState('');
  const [requisitos, setRequisitos] = useState('');
  const [rentaStr, setRentaStr] = useState('850.000');
  const [jornada, setJornada] = useState<'completa' | 'parcial' | 'turnos'>('completa');
  const [modalidad, setModalidad] = useState<'presencial' | 'hibrida' | 'teletrabajo'>('presencial');
  const [vacantes, setVacantes] = useState('1');
  const [fechaCierre, setFechaCierre] = useState('');
  const [inclusiva, setInclusiva] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [errorForm, setErrorForm] = useState<string | null>(null);

  const cargarDatos = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setErrorCarga(null);
    try {
      const [resOfs, resPosts] = await Promise.allSettled([
        fetchFromApi<OfertaLaboralItem[]>('/talento/ofertas?incluir_cerradas=true', {
          headers: { Authorization: `Bearer ${token}` },
        }),
        fetchFromApi<PostulacionAdminItem[]>('/talento/postulaciones', {
          headers: { Authorization: `Bearer ${token}` },
        }),
      ]);

      const errores: string[] = [];
      if (resOfs.status === 'fulfilled') {
        setOfertas(Array.isArray(resOfs.value) ? resOfs.value : []);
      } else {
        errores.push(`Ofertas: ${getErrorMessage(resOfs.reason)}`);
      }

      if (resPosts.status === 'fulfilled') {
        setPostulaciones(Array.isArray(resPosts.value) ? resPosts.value : []);
      } else {
        errores.push(`Postulaciones: ${getErrorMessage(resPosts.reason)}`);
      }

      if (errores.length > 0) {
        setErrorCarga(errores.join(' • '));
      }
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    cargarDatos();
  }, [cargarDatos]);

  const handleCrearOferta = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token) return;
    setErrorForm(null);
    if (titulo.trim().length < 3) return setErrorForm('Ingrese el título del cargo.');
    if (descripcion.trim().length < 15) return setErrorForm('Ingrese una descripción de al menos 15 caracteres.');

    setGuardando(true);
    try {
      const rentaNum = Number(rentaStr.replace(/[^0-9]/g, ''));
      await fetchFromApi<OfertaLaboralItem>('/talento/ofertas', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          titulo: titulo.trim(),
          unidad: unidad.trim(),
          descripcion: descripcion.trim(),
          requisitos: requisitos.trim(),
          rentaReferencialClp: rentaNum >= 100000 ? rentaNum : null,
          jornada,
          modalidad,
          vacantes: Math.max(1, Number(vacantes) || 1),
          fechaCierre: fechaCierre || null,
          inclusivaLey21015: inclusiva,
        }),
      });
      setTitulo('');
      setDescripcion('');
      setRequisitos('');
      setFechaCierre('');
      setMostrarForm(false);
      onSuccessMsg('Oferta laboral publicada. Ya es visible en el portal público "Trabaja con nosotros".');
      await cargarDatos();
    } catch (err: unknown) {
      setErrorForm(getErrorMessage(err));
    } finally {
      setGuardando(false);
    }
  };

  const handleToggleEstado = async (of: OfertaLaboralItem) => {
    if (!token) return;
    try {
      await fetchFromApi(`/talento/ofertas/${of.id}/estado`, {
        method: 'PATCH',
        headers: { Authorization: `Bearer ${token}` },
        body: JSON.stringify({ activa: !of.activa }),
      });
      onSuccessMsg(`Oferta ${of.codigo} marcada como ${!of.activa ? 'Activa' : 'Cerrada'}.`);
      await cargarDatos();
    } catch (err: unknown) {
      alert(getErrorMessage(err));
    }
  };

  const handleEliminar = (of: OfertaLaboralItem) => {
    setOfertaPorEliminar(of);
  };

  const handleConfirmarEliminarOferta = async () => {
    if (!token || !ofertaPorEliminar) return;
    const of = ofertaPorEliminar;
    setEliminandoOferta(true);
    try {
      await fetchFromApi(`/talento/ofertas/${of.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      setOfertaPorEliminar(null);
      onSuccessMsg(`Oferta ${of.codigo} eliminada.`);
      await cargarDatos();
    } catch (err: unknown) {
      setOfertaPorEliminar(null);
      alert(getErrorMessage(err));
    } finally {
      setEliminandoOferta(false);
    }
  };

  const handleObtenerCv = async (
    target: { folio: string; cvFilename?: string | null; cvTamanoBytes?: number | null },
    accion: 'descargar' | 'ver'
  ) => {
    if (!token || descargaEstado) return;
    const filename = target.cvFilename || `${target.folio}.pdf`;

    const ejecutarAccionBlob = (blob: Blob) => {
      const url = URL.createObjectURL(blob);
      if (accion === 'ver') {
        window.open(url, '_blank', 'noopener,noreferrer');
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      } else {
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 5_000);
      }
      setDescargaListaFolio(target.folio);
      setTimeout(() => {
        setDescargaListaFolio((actual) => (actual === target.folio ? null : actual));
      }, 4500);
    };

    // Caché instantánea de sesión: segunda descarga o vista previa en 0.01s sin volver a pedir los MB al servidor
    const cached = cvBlobCacheRef.current.get(target.folio);
    if (cached) {
      ejecutarAccionBlob(cached);
      return;
    }

    setDescargaEstado({
      folio: target.folio,
      accion,
      loaded: 0,
      total: target.cvTamanoBytes || 0,
      percent: 0,
    });
    try {
      const { blob } = await descargarArchivoConProgresoApi(
        `/talento/postulaciones/${encodeURIComponent(target.folio)}/cv`,
        (prog) => {
          setDescargaEstado({
            folio: target.folio,
            accion,
            loaded: prog.loaded,
            total: prog.total || target.cvTamanoBytes || 0,
            percent: prog.percent,
          });
        },
        token,
        target.cvTamanoBytes
      );
      cvBlobCacheRef.current.set(target.folio, blob);
      ejecutarAccionBlob(blob);
    } catch (err: unknown) {
      setErrorCarga(`Error al obtener el CV (${target.folio}): ${getErrorMessage(err)}`);
    } finally {
      setDescargaEstado(null);
    }
  };

  const postulacionesFiltradas = postulaciones.filter((p) => {
    if (filtroOfertaId === 'todas') return true;
    if (filtroOfertaId === 'espontanea') {
      return !p.ofertaId || Boolean(p.historial?.some((h) => !h.ofertaId));
    }
    return (
      String(p.ofertaId) === filtroOfertaId ||
      Boolean(p.historial?.some((h) => String(h.ofertaId) === filtroOfertaId))
    );
  });

  return (
    <div className="space-y-5">
      {errorCarga && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700">
          ⚠ {errorCarga}
        </div>
      )}

      {/* Cabecera de gestión RRHH */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-[#0c2b45] flex items-center gap-2">
            <Briefcase className="w-4 h-4 text-[#006799]" />
            <span>Gestión de Ofertas Laborales y Postulaciones (RRHH)</span>
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Las ofertas activas que publiques aquí aparecen automáticamente en el portal público &ldquo;Trabaja con nosotros&rdquo; (pantalla de inicio).
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex p-1 rounded-xl bg-slate-100 border border-slate-200/70">
            <button
              type="button"
              onClick={() => setSubTab('ofertas')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition cursor-pointer ${
                subTab === 'ofertas' ? 'bg-white text-[#006799] shadow-2xs' : 'text-slate-600'
              }`}
            >
              Ofertas ({ofertas.length})
            </button>
            <button
              type="button"
              onClick={() => setSubTab('postulaciones')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition cursor-pointer ${
                subTab === 'postulaciones' ? 'bg-white text-[#006799] shadow-2xs' : 'text-slate-600'
              }`}
            >
              Postulaciones ({postulaciones.length})
            </button>
          </div>

          {canManage && (
            <button
              type="button"
              onClick={() => {
                setSubTab('ofertas');
                setMostrarForm((prev) => !prev);
              }}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold text-white bg-gradient-to-r from-[#0c2b45] to-[#006799] hover:opacity-95 shadow-xs transition cursor-pointer"
            >
              {mostrarForm ? <X className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
              <span>{mostrarForm ? 'Cerrar Formulario' : 'Publicar Oferta Laboral'}</span>
            </button>
          )}
        </div>
      </div>

      {/* Formulario de Nueva Oferta */}
      {canManage && mostrarForm && (
        <form
          onSubmit={handleCrearOferta}
          className="bg-white p-5 sm:p-6 rounded-2xl border border-sky-200 shadow-sm space-y-4 animate-fade-in"
        >
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <h3 className="text-sm font-extrabold text-[#0c2b45]">
              Nueva Oferta de Empleo Disponible
            </h3>
            <span className="text-[11px] font-semibold text-[#006799] bg-sky-50 px-2.5 py-0.5 rounded-full">
              Visible en &ldquo;Trabaja con nosotros&rdquo;
            </span>
          </div>

          {errorForm && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-bold text-rose-700">
              ⚠ {errorForm}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Título del Cargo *</label>
              <input
                type="text"
                required
                value={titulo}
                onChange={(e) => setTitulo(e.target.value)}
                placeholder="Ej: Administrativo/a de Atención Ciudadana"
                className="w-full px-3.5 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]/30"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Unidad / Departamento *</label>
              <input
                type="text"
                required
                value={unidad}
                onChange={(e) => setUnidad(e.target.value)}
                placeholder="Ej: DIDECO, Secretaría Municipal, Obras..."
                className="w-full px-3.5 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]/30"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Renta Referencial (CLP)</label>
              <input
                type="text"
                value={rentaStr}
                onChange={(e) => {
                  const d = e.target.value.replace(/[^0-9]/g, '');
                  setRentaStr(d ? Number(d).toLocaleString('es-CL') : '');
                }}
                placeholder="850.000"
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl tabular-nums"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Jornada</label>
              <select
                value={jornada}
                onChange={(e) => setJornada(e.target.value as 'completa' | 'parcial' | 'turnos')}
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl"
              >
                <option value="completa">Jornada Completa</option>
                <option value="parcial">Jornada Parcial</option>
                <option value="turnos">Sistema de Turnos</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Modalidad</label>
              <select
                value={modalidad}
                onChange={(e) => setModalidad(e.target.value as 'presencial' | 'hibrida' | 'teletrabajo')}
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl"
              >
                <option value="presencial">Presencial</option>
                <option value="hibrida">Híbrida</option>
                <option value="teletrabajo">Teletrabajo</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Cupos</label>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={vacantes}
                  onChange={(e) => setVacantes(e.target.value)}
                  className="w-full px-2.5 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Cierre</label>
                <input
                  type="date"
                  value={fechaCierre}
                  onChange={(e) => setFechaCierre(e.target.value)}
                  className="w-full px-2 py-2 text-[11px] bg-slate-50 border border-slate-200 rounded-xl"
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Descripción del Cargo y Funciones *
              </label>
              <textarea
                rows={3}
                required
                value={descripcion}
                onChange={(e) => setDescripcion(e.target.value)}
                placeholder="Detalle las principales funciones y objetivos del puesto..."
                className="w-full px-3.5 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]/30"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Requisitos y Perfil Deseado
              </label>
              <textarea
                rows={3}
                value={requisitos}
                onChange={(e) => setRequisitos(e.target.value)}
                placeholder="Ej: Título técnico o profesional, manejo de Excel, experiencia en atención de público..."
                className="w-full px-3.5 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#006799]/30"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={inclusiva}
                onChange={(e) => setInclusiva(e.target.checked)}
                className="w-4 h-4 rounded border-slate-300 text-[#006799]"
              />
              <span>Oferta inclusiva sujeta a Ley N° 21.015</span>
            </label>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setMostrarForm(false)}
                className="px-4 py-2 text-xs font-semibold text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-xl cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="px-5 py-2 text-xs font-bold text-white bg-emerald-700 hover:bg-emerald-800 rounded-xl shadow-xs transition disabled:opacity-60 cursor-pointer"
              >
                {guardando ? 'Publicando...' : '✓ Publicar Oferta'}
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Listado de Ofertas */}
      {subTab === 'ofertas' && (
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
          {loading ? (
            <div className="p-8 text-center text-xs text-slate-400">Cargando ofertas laborales...</div>
          ) : ofertas.length === 0 ? (
            <div className="p-10 text-center space-y-2">
              <p className="text-sm font-bold text-slate-700">No hay ofertas laborales publicadas aún</p>
              <p className="text-xs text-slate-500">
                Haz clic en <strong>Publicar Oferta Laboral</strong> para crear una vacante visible en el portal público &ldquo;Trabaja con nosotros&rdquo;.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {ofertas.map((of) => (
                <div
                  key={of.id}
                  className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 hover:bg-slate-50/70 transition"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-[11px] font-bold text-[#006799] bg-sky-50 border border-sky-200 px-2 py-0.5 rounded-md">
                        {of.codigo}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                          of.activa
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                            : 'bg-slate-100 text-slate-500 border-slate-200'
                        }`}
                      >
                        {of.activa ? '● Activa' : '○ Cerrada'}
                      </span>
                      {of.inclusivaLey21015 && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-sky-50 text-[#006799]">
                          <HeartHandshake className="w-3 h-3" /> Ley 21.015
                        </span>
                      )}
                      <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
                        <Users className="w-3.5 h-3.5 text-slate-400" />
                        {of.postulacionesCount}{' '}
                        {of.postulacionesCount === 1 ? 'postulante' : 'postulantes'}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900">{of.titulo}</h4>
                    <p className="text-xs text-slate-500">
                      {of.unidad} • {of.vacantes} {of.vacantes === 1 ? 'vacante' : 'vacantes'}
                      {of.rentaReferencialClp ? ` • ${formatCurrency(of.rentaReferencialClp)}` : ''}
                      {of.fechaCierre ? ` • Cierre: ${of.fechaCierre}` : ''}
                    </p>
                  </div>

                  {canManage && (
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleToggleEstado(of)}
                        className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition cursor-pointer ${
                          of.activa
                            ? 'text-amber-800 bg-amber-50 hover:bg-amber-100 border-amber-200'
                            : 'text-emerald-800 bg-emerald-50 hover:bg-emerald-100 border-emerald-200'
                        }`}
                      >
                        {of.activa ? 'Cerrar Oferta' : 'Reabrir'}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleEliminar(of)}
                        className="p-2 rounded-xl text-rose-600 hover:bg-rose-50 border border-transparent hover:border-rose-200 transition cursor-pointer"
                        title="Eliminar oferta"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Listado de Postulaciones Recibidas */}
      {subTab === 'postulaciones' && (
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
          {postulaciones.length > 0 && (
            <div className="px-4 sm:px-5 py-3 bg-slate-50/80 border-b border-slate-200/70 flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs font-semibold text-slate-600">
                Mostrando {postulacionesFiltradas.length} de {postulaciones.length}{' '}
                {postulaciones.length === 1 ? 'postulación' : 'postulaciones'}
              </span>
              <select
                value={filtroOfertaId}
                onChange={(e) => setFiltroOfertaId(e.target.value)}
                className="px-3 py-1.5 text-xs bg-white border border-slate-200 rounded-xl text-slate-700 font-medium"
              >
                <option value="todas">Todas las convocatorias</option>
                <option value="espontanea">Solo postulaciones espontáneas</option>
                {ofertas.map((of) => (
                  <option key={of.id} value={String(of.id)}>
                    {of.codigo} — {of.titulo} ({of.postulacionesCount})
                  </option>
                ))}
              </select>
            </div>
          )}

          {loading ? (
            <div className="p-8 text-center text-xs text-slate-400">Cargando postulaciones...</div>
          ) : postulacionesFiltradas.length === 0 ? (
            <div className="p-10 text-center text-xs text-slate-500">
              {postulaciones.length === 0
                ? 'Aún no se han recibido postulaciones en el portal de Talento.'
                : 'No hay postulaciones para la convocatoria seleccionada.'}
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {postulacionesFiltradas.map((p) => {
                const abierto = expandidoFolio === p.folio;
                return (
                  <div key={p.folio} className="p-4 sm:p-5 hover:bg-slate-50/70 transition space-y-3">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="space-y-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-mono text-[11px] font-bold text-[#006799] bg-sky-50 border border-sky-200 px-2 py-0.5 rounded-md">
                            {p.folio}
                          </span>
                          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full">
                            <CheckCircle2 className="w-3 h-3" /> {p.estado}
                          </span>
                          {p.poseeDiscapacidadLey21015 && (
                            <span className="text-[10px] font-bold bg-sky-50 text-[#006799] border border-sky-200 px-2 py-0.5 rounded-full">
                              Ley 21.015
                            </span>
                          )}
                          {p.ofertaTitulo && (
                            <span className="text-[11px] font-bold text-slate-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-md">
                              Última oferta: {p.ofertaTitulo}
                            </span>
                          )}
                          {(p.totalPostulaciones ?? 1) > 1 && (
                            <span className="text-[10px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-200 px-2 py-0.5 rounded-full">
                              {p.totalPostulaciones} postulaciones en historial
                            </span>
                          )}
                          {(p.documentosCvCount ?? 0) > 1 && (
                            <span className="text-[10px] font-semibold bg-slate-100 text-slate-700 border border-slate-200 px-2 py-0.5 rounded-full">
                              {p.documentosCvCount} versiones de CV
                            </span>
                          )}
                        </div>
                        <h4 className="text-sm font-bold text-slate-900">
                          {p.nombreCompleto} <span className="font-mono text-xs text-slate-500">({p.run})</span>
                        </h4>
                        <p className="text-xs text-slate-500">
                          {p.email} • {p.telefono} • {p.comuna} • Renta esperada: {formatCurrency(p.rentaEsperadaClp)}
                        </p>
                      </div>

                      <div className="flex items-center gap-2 shrink-0 flex-wrap">
                        <button
                          type="button"
                          onClick={() => setExpandidoFolio(abierto ? null : p.folio)}
                          className="inline-flex items-center gap-1 px-3 py-2 rounded-xl text-xs font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 transition cursor-pointer"
                        >
                          <span>{abierto ? 'Ocultar' : 'Ver detalle'}</span>
                          {abierto ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                        </button>
                        {p.tieneCv && p.cvFilename && (() => {
                          const enDescarga = descargaEstado?.folio === p.folio;
                          const otraDescargaActiva = descargaEstado !== null && !enDescarga;
                          const esPdf = p.cvFilename.toLowerCase().endsWith('.pdf');
                          const tamLabel = formatBytesCompact(p.cvTamanoBytes);
                          const yaEnCache = cvBlobCacheRef.current.has(p.folio);
                          return (
                            <>
                              {esPdf && (
                                <button
                                  type="button"
                                  disabled={enDescarga || otraDescargaActiva}
                                  onClick={() => handleObtenerCv(p, 'ver')}
                                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold text-slate-700 bg-white hover:bg-slate-100 border border-slate-200 transition cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                                  title="Abrir PDF en una nueva pestaña"
                                >
                                  {enDescarga && descargaEstado?.accion === 'ver' ? (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin text-[#006799]" />
                                  ) : (
                                    <ExternalLink className="w-3.5 h-3.5 text-[#006799]" />
                                  )}
                                  <span>Ver PDF</span>
                                </button>
                              )}
                              <button
                                type="button"
                                disabled={enDescarga || otraDescargaActiva}
                                onClick={() => handleObtenerCv(p, 'descargar')}
                                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold text-[#006799] bg-sky-50 hover:bg-sky-100 border border-sky-200 transition cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed"
                              >
                                {enDescarga && descargaEstado?.accion === 'descargar' ? (
                                  <>
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                    <span>
                                      {descargaEstado.percent !== null
                                        ? `Descargando ${descargaEstado.percent}%...`
                                        : 'Descargando...'}
                                    </span>
                                  </>
                                ) : (
                                  <>
                                    <Download className="w-3.5 h-3.5" />
                                    <span>
                                      {yaEnCache
                                        ? 'Descargar CV (Listo)'
                                        : tamLabel
                                          ? `Descargar CV (${tamLabel})`
                                          : 'Descargar CV'}
                                    </span>
                                  </>
                                )}
                              </button>
                            </>
                          );
                        })()}
                      </div>
                    </div>

                    {/* Barra de progreso en vivo de descarga / confirmación */}
                    {descargaEstado?.folio === p.folio && (
                      <div className="p-3 rounded-xl bg-sky-50/90 border border-sky-200 space-y-1.5">
                        <div className="flex items-center justify-between text-[11px] font-bold text-[#0c2b45]">
                          <span>
                            {descargaEstado.loaded === 0
                              ? 'Preparando archivo CV desde el servidor...'
                              : descargaEstado.accion === 'ver'
                                ? `Cargando vista previa del CV (${descargaEstado.percent ?? 0}%)`
                                : `Descargando CV (${descargaEstado.percent ?? 0}%)`}
                          </span>
                          <span className="font-mono text-[#006799] tabular-nums">
                            {descargaEstado.total > 0
                              ? `${formatBytesCompact(descargaEstado.loaded)} / ${formatBytesCompact(descargaEstado.total)}`
                              : formatBytesCompact(descargaEstado.loaded)}
                          </span>
                        </div>
                        <div className="w-full h-2 rounded-full bg-sky-200/80 overflow-hidden">
                          <div
                            className={`h-full rounded-full bg-gradient-to-r from-[#006799] to-emerald-600 transition-all duration-150 ${
                              descargaEstado.loaded === 0 ? 'animate-pulse w-1/4' : ''
                            }`}
                            style={
                              descargaEstado.loaded > 0
                                ? { width: `${descargaEstado.percent ?? 50}%` }
                                : undefined
                            }
                          />
                        </div>
                      </div>
                    )}

                    {descargaListaFolio === p.folio && descargaEstado?.folio !== p.folio && (
                      <div className="px-3 py-2 rounded-xl bg-emerald-50 border border-emerald-200 text-[11px] font-bold text-emerald-800 flex items-center gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                        <span>CV listo y descargado ({p.cvFilename}). Las próximas descargas en esta sesión serán instantáneas.</span>
                      </div>
                    )}

                    {abierto && (
                      <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80 space-y-2.5 text-xs">
                        {p.resumenProfesional && (
                          <div>
                            <span className="font-bold text-slate-700 block mb-0.5">Resumen Profesional:</span>
                            <p className="text-slate-600 leading-relaxed">{p.resumenProfesional}</p>
                          </div>
                        )}
                        <div className="flex flex-wrap gap-3 text-[11px] text-slate-600">
                          {p.direccion && (
                            <span>
                              <strong>Domicilio:</strong> {p.direccion}, {p.comuna}
                            </span>
                          )}
                          <span>
                            <strong>Jornada:</strong> {p.jornadaDeseada}
                          </span>
                          <span>
                            <strong>Modalidad:</strong> {p.modalidadDeseada}
                          </span>
                          {p.credencialRndSenadis && (
                            <span>
                              <strong>RND/SENADIS:</strong> {p.credencialRndSenadis}
                            </span>
                          )}
                        </div>
                        {p.competencias && p.competencias.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {p.competencias.map((c) => (
                              <span
                                key={c.id}
                                className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-white border border-slate-200 text-slate-700"
                              >
                                {c.nombre}
                              </span>
                            ))}
                          </div>
                        )}
                        {p.educaciones && p.educaciones.length > 0 && (
                          <div>
                            <span className="font-bold text-slate-700 block mb-0.5">Educación:</span>
                            <ul className="list-disc list-inside text-slate-600 space-y-0.5">
                              {p.educaciones.map((e, i) => (
                                <li key={i}>
                                  {e.titulo} — {e.institucion} ({e.estadoEstudios})
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {p.experiencias && p.experiencias.length > 0 && (
                          <div>
                            <span className="font-bold text-slate-700 block mb-0.5">Experiencia Laboral:</span>
                            <ul className="list-disc list-inside text-slate-600 space-y-0.5">
                              {p.experiencias.map((ex, i) => (
                                <li key={i}>
                                  {ex.cargo} en {ex.empresa}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {p.historial && p.historial.length > 0 && (
                          <div className="pt-2 border-t border-slate-200/80 space-y-2">
                            <span className="font-bold text-[#0c2b45] block">
                              Historial de Postulaciones del Perfil ({p.historial.length}):
                            </span>
                            <div className="space-y-1.5">
                              {p.historial.map((h) => {
                                const hDescargando = descargaEstado?.folio === h.folio;
                                const hLabelTipo =
                                  h.tipoEvento === 'ACTUALIZACION_OFERTA'
                                    ? 'Actualización'
                                    : h.tipoEvento === 'POSTULACION_ESPONTANEA'
                                      ? 'Espontánea'
                                      : 'Postulación';
                                return (
                                  <div
                                    key={h.folio}
                                    className="p-2.5 rounded-lg bg-white border border-slate-200/90 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                                  >
                                    <div className="space-y-0.5 min-w-0">
                                      <div className="flex items-center gap-1.5 flex-wrap">
                                        <span className="font-mono text-[11px] font-bold text-[#006799]">
                                          {h.folio}
                                        </span>
                                        <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-slate-100 text-slate-700">
                                          {hLabelTipo}
                                        </span>
                                        {h.cvReutilizado && (
                                          <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                                            CV reutilizado
                                          </span>
                                        )}
                                        <span className="text-[10px] text-slate-400">
                                          {new Date(h.fechaIngreso).toLocaleString('es-CL')}
                                        </span>
                                      </div>
                                      <p className="text-[11px] text-slate-700 font-semibold truncate">
                                        {h.ofertaTitulo || 'Postulación espontánea (Base General de Talentos)'}
                                      </p>
                                      {h.cvFilename && (
                                        <p className="text-[10px] text-slate-500 truncate">
                                          Documento: {h.cvFilename}
                                          {h.cvTamanoBytes ? ` (${formatBytesCompact(h.cvTamanoBytes)})` : ''}
                                        </p>
                                      )}
                                    </div>
                                    {h.tieneCv && h.cvFilename && (
                                      <div className="flex items-center gap-1.5 shrink-0">
                                        {h.cvFilename.toLowerCase().endsWith('.pdf') && (
                                          <button
                                            type="button"
                                            disabled={descargaEstado !== null}
                                            onClick={() => handleObtenerCv(h, 'ver')}
                                            className="px-2.5 py-1 rounded-lg text-[11px] font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 transition cursor-pointer disabled:opacity-50"
                                          >
                                            Ver PDF
                                          </button>
                                        )}
                                        <button
                                          type="button"
                                          disabled={descargaEstado !== null}
                                          onClick={() => handleObtenerCv(h, 'descargar')}
                                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-bold text-[#006799] bg-sky-50 hover:bg-sky-100 border border-sky-200 transition cursor-pointer disabled:opacity-50"
                                        >
                                          {hDescargando ? (
                                            <Loader2 className="w-3 h-3 animate-spin" />
                                          ) : (
                                            <Download className="w-3 h-3" />
                                          )}
                                          <span>
                                            {hDescargando
                                              ? `${descargaEstado?.percent ?? 0}%`
                                              : 'Descargar'}
                                          </span>
                                        </button>
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Modal de Confirmación Explicativo al Eliminar Oferta Laboral */}
      {ofertaPorEliminar && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-rose-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-rose-600 to-rose-700 text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Eliminar Oferta Laboral</h3>
                <p className="text-[11px] text-rose-100 mt-0.5">{ofertaPorEliminar.codigo}</p>
              </div>
              <button
                type="button"
                disabled={eliminandoOferta}
                onClick={() => setOfertaPorEliminar(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <div className="p-6 space-y-4 text-xs text-slate-700">
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-950 space-y-1">
                <div className="font-bold">{ofertaPorEliminar.titulo}</div>
                <div className="text-[11px]">
                  Unidad: {ofertaPorEliminar.unidad} • Estado:{' '}
                  <strong>{ofertaPorEliminar.activa ? 'Activa' : 'Cerrada'}</strong>
                </div>
              </div>
              <p className="font-semibold text-slate-800">
                ¿Estás seguro de eliminar definitivamente esta oferta laboral? Al confirmar:
              </p>
              <ul className="list-disc pl-5 space-y-1.5 text-slate-600 leading-relaxed">
                <li>
                  Desaparecerá de inmediato de la cartelera pública de postulaciones laborales.
                </li>
                <li>
                  Si solo deseas dejar de recibir nuevas postulaciones manteniendo el registro, usa{' '}
                  <strong>Cerrar</strong> en lugar de eliminar.
                </li>
              </ul>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  disabled={eliminandoOferta}
                  onClick={() => setOfertaPorEliminar(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={eliminandoOferta}
                  onClick={handleConfirmarEliminarOferta}
                  className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {eliminandoOferta ? 'Eliminando...' : 'Sí, Eliminar Oferta'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
