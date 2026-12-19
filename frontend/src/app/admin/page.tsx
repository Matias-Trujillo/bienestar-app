'use client';

import React, { useEffect, useState, useCallback } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Mail, KeyRound, Send, CheckCircle2, AlertTriangle, ExternalLink } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { fetchFromApi } from '@/lib/api';
import { getErrorMessage } from '@/lib/utils';
import { User, AdminStats, ParametroSistemaItem, BonoFormData, PermisoRolAdminItem } from '@/types';
import { AdminDashboardHeader } from '@/components/admin/AdminDashboardHeader';
import { GestionUsuariosTable } from '@/components/admin/GestionUsuariosTable';
import { AuditLogViewer, AuditLogItem } from '@/components/admin/AuditLogViewer';
import { ModalEditarUsuario } from '@/components/admin/ModalEditarUsuario';
import { CatalogoBonosAdmin, BonoAdminItem } from '@/components/admin/CatalogoBonosAdmin';
import { ModalCrearEditarBono } from '@/components/admin/ModalCrearEditarBono';
import { OfertasLaboralesAdmin } from '@/components/admin/OfertasLaboralesAdmin';
import { PermisosRolesAdminPanel } from '@/components/admin/PermisosRolesAdminPanel';
import {
  ModalCargaMasivaSocios,
  esCuentaAutorizadaCargaMasiva,
} from '@/components/admin/ModalCargaMasivaSocios';

type TabAdmin = 'usuarios' | 'permisos' | 'bonos' | 'ofertas' | 'auditoria' | 'parametros';

export default function AdminPage() {
  const { user, token, isAdminView, isLoading: authLoading } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState<TabAdmin>('usuarios');

  // Estados de datos
  const [usuarios, setUsuarios] = useState<User[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [bonos, setBonos] = useState<BonoAdminItem[]>([]);
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [parametros, setParametros] = useState<ParametroSistemaItem[]>([]);
  const [permisosRoles, setPermisosRoles] = useState<PermisoRolAdminItem[]>([]);
  const [loadingPermisos, setLoadingPermisos] = useState(false);

  const [loadingUsuarios, setLoadingUsuarios] = useState(true);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [loadingBonos, setLoadingBonos] = useState(true);
  const [mensajeExito, setMensajeExito] = useState<string | null>(null);

  // Modales
  const [usuarioSeleccionado, setUsuarioSeleccionado] = useState<User | null>(null);
  const [modoModalUsuario, setModoModalUsuario] = useState<'general' | 'reset_password'>('general');
  const [bonoSeleccionado, setBonoSeleccionado] = useState<BonoAdminItem | null>(null);
  const [bonoPorEliminar, setBonoPorEliminar] = useState<BonoAdminItem | null>(null);
  const [eliminandoBono, setEliminandoBono] = useState(false);
  const [modalBonoOpen, setModalBonoOpen] = useState(false);
  const [modalCargaMasivaOpen, setModalCargaMasivaOpen] = useState(false);
  const puedeCargaMasiva = esCuentaAutorizadaCargaMasiva(user?.email, user?.rut);

  // Estado formulario rápido SMTP
  const [smtpUser, setSmtpUser] = useState('bperalillo@gmail.com');
  const [smtpPassword, setSmtpPassword] = useState('');
  const [smtpHost, setSmtpHost] = useState('smtp.gmail.com');
  const [smtpPort, setSmtpPort] = useState('587');
  const [smtpDestinatarioPrueba, setSmtpDestinatarioPrueba] = useState('fabian_07915@hotmail.com');
  const [probandoSmtp, setProbandoSmtp] = useState(false);
  const [resultadoSmtp, setResultadoSmtp] = useState<{ ok: boolean; msg: string } | null>(null);

  const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const sueldoBaseG15 = Number(
    parametros.find((p) => p.clave === 'SUELDO_BASE_GRADO_15')?.valor || 750000
  );

  const cargarUsuarios = useCallback(async () => {
    if (!token) return;
    setLoadingUsuarios(true);
    try {
      const data = await fetchFromApi<User[]>('/auth/usuarios', { headers: authHeaders });
      setUsuarios(data);
    } catch {
    } finally {
      setLoadingUsuarios(false);
    }
  }, [token]);

  const cargarBonos = useCallback(async () => {
    if (!token) return;
    setLoadingBonos(true);
    try {
      const data = await fetchFromApi<BonoAdminItem[]>('/admin/bonos', { headers: authHeaders });
      setBonos(data);
    } catch {
      setBonos([]);
    } finally {
      setLoadingBonos(false);
    }
  }, [token]);

  const cargarStats = useCallback(async () => {
    if (!token) return;
    try {
      const data = await fetchFromApi<AdminStats>('/admin/stats', { headers: authHeaders });
      setStats(data);
    } catch {}
  }, [token]);

  const cargarAuditLogs = useCallback(async () => {
    if (!token) return;
    setLoadingLogs(true);
    try {
      const data = await fetchFromApi<AuditLogItem[]>('/admin/audit-logs?limit=150', { headers: authHeaders });
      setAuditLogs(data);
    } catch {
      setAuditLogs([]);
    } finally {
      setLoadingLogs(false);
    }
  }, [token]);

  const cargarParametros = useCallback(async () => {
    if (!token) return;
    try {
      const data = await fetchFromApi<ParametroSistemaItem[]>('/admin/parametros', { headers: authHeaders });
      setParametros(data);
      const u = data.find((p) => p.clave === 'SMTP_USER')?.valor || '';
      const pwd = data.find((p) => p.clave === 'SMTP_PASSWORD')?.valor || '';
      const h = data.find((p) => p.clave === 'SMTP_HOST')?.valor || 'smtp.gmail.com';
      const prt = data.find((p) => p.clave === 'SMTP_PORT')?.valor || '587';
      if (u && !u.toLowerCase().includes('@hotmail.')) {
        setSmtpUser(u);
        if (h) setSmtpHost(h);
      } else {
        setSmtpUser('bperalillo@gmail.com');
        setSmtpHost('smtp.gmail.com');
      }
      if (pwd) setSmtpPassword(pwd);
      if (prt) setSmtpPort(prt);
    } catch {}
  }, [token]);

  // Conecta el botón "Guardar y Probar SMTP" con POST /admin/smtp-config para persistir credenciales y enviar correo de verificación.
  const handleGuardarYProbarSmtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setResultadoSmtp(null);
    setProbandoSmtp(true);
    try {
      const res = await fetchFromApi<{ enviado: boolean; mensaje: string; smtp_host: string }>(
        '/admin/smtp-config',
        {
          method: 'POST',
          headers: authHeaders,
          body: JSON.stringify({
            smtp_host: smtpHost,
            smtp_port: Number(smtpPort) || 587,
            smtp_user: smtpUser,
            smtp_password: smtpPassword,
            destinatario_prueba: smtpDestinatarioPrueba,
          }),
        }
      );
      setSmtpHost(res.smtp_host);
      setResultadoSmtp({ ok: res.enviado, msg: res.mensaje });
      await cargarParametros();
    } catch (err: unknown) {
      setResultadoSmtp({ ok: false, msg: getErrorMessage(err) || 'Error al probar conexión SMTP.' });
    } finally {
      setProbandoSmtp(false);
    }
  };

  const esSuperusuario = Boolean(user?.isSuperuser || user?.rol === 'superusuario');
  const puedeAccederAdmin = Boolean(esSuperusuario || user?.puedeAccederAdmin);

  const cargarPermisosRoles = useCallback(async () => {
    if (!token || !esSuperusuario) return;
    setLoadingPermisos(true);
    try {
      const data = await fetchFromApi<PermisoRolAdminItem[]>('/admin/permisos-roles', {
        headers: authHeaders,
      });
      setPermisosRoles(Array.isArray(data) ? data : []);
    } catch {
      setPermisosRoles([]);
    } finally {
      setLoadingPermisos(false);
    }
  }, [token, esSuperusuario]);

  // Actualiza en vivo el permiso de un rol sobre /admin llamando a PUT /admin/permisos-roles/{rol}.
  const handleTogglePermisoRol = async (rol: string, nuevoEstado: boolean) => {
    await fetchFromApi<PermisoRolAdminItem>(`/admin/permisos-roles/${rol}`, {
      method: 'PUT',
      headers: authHeaders,
      body: JSON.stringify({ puedeAccederAdmin: nuevoEstado }),
    });
    setMensajeExito(
      nuevoEstado
        ? `Acceso a Administración HABILITADO para el rol "${rol}" con trazabilidad en auditoría.`
        : `Acceso a Administración REVOCADO para el rol "${rol}" con trazabilidad en auditoría.`
    );
    setTimeout(() => setMensajeExito(null), 6000);
    await cargarPermisosRoles();
    await cargarStats();
  };

  useEffect(() => {
    if (!authLoading && user && !isAdminView) {
      router.replace('/');
      return;
    }
    if (!isAdminView || !puedeAccederAdmin) return;
    cargarUsuarios();
    cargarBonos();
    cargarStats();
    cargarParametros();
    if (esSuperusuario) {
      cargarPermisosRoles();
    }
  }, [
    authLoading,
    user,
    isAdminView,
    puedeAccederAdmin,
    esSuperusuario,
    router,
    cargarUsuarios,
    cargarBonos,
    cargarStats,
    cargarParametros,
    cargarPermisosRoles,
  ]);

  useEffect(() => {
    if (tab === 'auditoria') {
      cargarAuditLogs();
    }
  }, [tab, cargarAuditLogs]);

  // Envía los cambios del modal de edición (rol, estado, meses de antigüedad o clave temporal) a PATCH /admin/usuarios/{id}.
  const handleGuardarUsuario = async (id: string, payload: Record<string, unknown>) => {
    await fetchFromApi(`/admin/usuarios/${id}`, {
      method: 'PATCH',
      headers: authHeaders,
      body: JSON.stringify(payload),
    });
    setMensajeExito(
      payload.nueva_password
        ? 'Contraseña restablecida y desbloqueada. El socio deberá crear su propia clave al iniciar sesión.'
        : 'Estado del socio, rol y seguridad actualizados en la bitácora de auditoría.'
    );
    setTimeout(() => setMensajeExito(null), 6000);
    await cargarUsuarios();
    await cargarStats();
  };

  const handleAccionRapidaSeguridad = async (
    id: string,
    payload: Record<string, unknown>,
    mensajeConfirmacion: string
  ) => {
    await fetchFromApi(`/admin/usuarios/${id}`, {
      method: 'PATCH',
      headers: authHeaders,
      body: JSON.stringify(payload),
    });
    setMensajeExito(mensajeConfirmacion);
    setTimeout(() => setMensajeExito(null), 5000);
    await cargarUsuarios();
    await cargarStats();
  };

  const handleEliminarUsuario = async (u: User) => {
    try {
      const res = await fetchFromApi<{ mensaje: string }>(`/admin/usuarios/${u.id}`, {
        method: 'DELETE',
        headers: authHeaders,
      });
      setMensajeExito(res.mensaje || `Usuario ${u.nombreCompleto} eliminado exitosamente.`);
      setTimeout(() => setMensajeExito(null), 6000);
      await cargarUsuarios();
      await cargarStats();
      await cargarAuditLogs();
    } catch (err: unknown) {
      alert(getErrorMessage(err) || 'No se pudo eliminar el usuario.');
    }
  };

  const handleActualizarParametro = async (clave: string, valor: string) => {
    try {
      await fetchFromApi('/admin/parametros', {
        method: 'PUT',
        headers: authHeaders,
        body: JSON.stringify({ clave, valor }),
      });
      setMensajeExito(`Parámetro "${clave}" actualizado con trazabilidad de auditoría.`);
      setTimeout(() => setMensajeExito(null), 5000);
      await cargarParametros();
      await cargarBonos();
    } catch (err: unknown) {
      alert(getErrorMessage(err) || 'Error al actualizar');
    }
  };

  // Crea (POST /admin/bonos) o modifica (PATCH /admin/bonos/{id}) un beneficio del catálogo dinámico.
  const handleCrearEditarBono = async (data: BonoFormData, isEditing: boolean, bonoId?: number) => {
    if (isEditing && bonoId) {
      await fetchFromApi(`/admin/bonos/${bonoId}`, {
        method: 'PATCH',
        headers: authHeaders,
        body: JSON.stringify(data),
      });
      setMensajeExito(`Beneficio "${data.nombre}" actualizado con éxito en el Catálogo de Beneficios.`);
    } else {
      await fetchFromApi('/admin/bonos', {
        method: 'POST',
        headers: authHeaders,
        body: JSON.stringify(data),
      });
      setMensajeExito(`¡Nuevo Beneficio "${data.nombre}" creado y activado en Beneficios Sociales!`);
    }
    setTimeout(() => setMensajeExito(null), 6000);
    await cargarBonos();
  };

  const handleToggleActivoBono = async (b: BonoAdminItem) => {
    try {
      await fetchFromApi(`/admin/bonos/${b.id}`, {
        method: 'PATCH',
        headers: authHeaders,
        body: JSON.stringify({ activo: !b.activo }),
      });
      setMensajeExito(`Bono "${b.nombre}" ahora está ${!b.activo ? 'VISIBLE' : 'OCULTO'} en el portal de socios.`);
      setTimeout(() => setMensajeExito(null), 5000);
      await cargarBonos();
    } catch (err: unknown) {
      alert(getErrorMessage(err) || 'Error al cambiar estado');
    }
  };

  const handleEliminarBono = (b: BonoAdminItem) => {
    setBonoPorEliminar(b);
  };

  const handleConfirmarEliminarBono = async () => {
    if (!bonoPorEliminar) return;
    const b = bonoPorEliminar;
    setEliminandoBono(true);
    try {
      await fetchFromApi(`/admin/bonos/${b.id}`, {
        method: 'DELETE',
        headers: authHeaders,
      });
      setBonoPorEliminar(null);
      setMensajeExito(`Beneficio "${b.nombre}" eliminado exitosamente del catálogo.`);
      setTimeout(() => setMensajeExito(null), 5000);
      await cargarBonos();
      await cargarAuditLogs();
    } catch (err: unknown) {
      setBonoPorEliminar(null);
      alert(getErrorMessage(err) || 'Error al eliminar beneficio');
    } finally {
      setEliminandoBono(false);
    }
  };

  if (!puedeAccederAdmin) {
    return (
      <div className="min-h-[60vh] flex flex-col items-center justify-center p-6 text-center animate-fade-in">
        <div className="w-16 h-16 rounded-2xl bg-rose-100 text-rose-600 flex items-center justify-center mb-4">
          <svg className="w-8 h-8" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z" />
          </svg>
        </div>
        <h2 className="text-xl font-bold text-slate-800 mb-2">Acceso Restringido</h2>
        <p className="text-sm text-slate-500 max-w-md mb-6">
          El módulo de Administración está reservado exclusivamente para el Superusuario y los roles que éste haya habilitado expresamente.
        </p>
        <Link
          href="/"
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-slate-900 text-white text-sm font-semibold hover:bg-slate-800 transition shadow-sm"
        >
          Volver al Resumen General
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-12 animate-fade-in">
      {/* Encabezado y Métricas */}
      <AdminDashboardHeader
        stats={stats}
        onRefresh={() => {
          cargarUsuarios();
          cargarBonos();
          cargarStats();
          cargarAuditLogs();
          cargarParametros();
        }}
      />

      {mensajeExito && (
        <div className="p-4 rounded-2xl bg-emerald-50 border border-emerald-200 text-[#166534] text-xs font-bold flex items-center justify-between shadow-2xs animate-fade-in">
          <div className="flex items-center gap-2">
            <span>✓</span>
            <span>{mensajeExito}</span>
          </div>
          <button onClick={() => setMensajeExito(null)} className="text-emerald-700 hover:text-emerald-950 font-bold ml-4">
            ✕
          </button>
        </div>
      )}

      {/* Navegación por Pestañas Moderna */}
      <div className="flex items-center justify-between border-b border-slate-200/80 pb-3 flex-wrap gap-3 min-w-0">
        <div className="inline-flex items-center gap-1.5 p-1 bg-slate-100 rounded-xl border border-slate-200/70 flex-wrap">
          <button
            onClick={() => setTab('bonos')}
            className={`px-3.5 py-2 rounded-lg text-xs font-bold transition-all flex items-center gap-2 ${
              tab === 'bonos'
                ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-xs'
                : 'text-slate-600 hover:bg-white/80 hover:text-slate-900'
            }`}
          >
            <span>Catálogo de Bonos & %</span>
            {bonos.length > 0 && (
              <span className={`px-2 py-0.5 rounded-full text-[10px] font-mono tabular-nums ${tab === 'bonos' ? 'bg-white/20 text-white' : 'bg-white text-[#006799] border border-slate-200'}`}>
                {bonos.length}
              </span>
            )}
          </button>

          <button
            onClick={() => setTab('usuarios')}
            className={`px-3.5 py-2 rounded-lg text-xs font-bold transition-all ${
              tab === 'usuarios'
                ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-xs'
                : 'text-slate-600 hover:bg-white/80 hover:text-slate-900'
            }`}
          >
            Usuarios, Roles y Claves
          </button>

          {esSuperusuario && (
            <button
              onClick={() => setTab('permisos')}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold transition-all ${
                tab === 'permisos'
                  ? 'bg-gradient-to-r from-purple-700 to-[#006799] text-white shadow-xs'
                  : 'text-purple-700 bg-purple-50/70 hover:bg-purple-100/70'
              }`}
            >
              Permisos por Rol
            </button>
          )}

          <button
            onClick={() => setTab('ofertas')}
            className={`px-3.5 py-2 rounded-lg text-xs font-bold transition-all ${
              tab === 'ofertas'
                ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-xs'
                : 'text-slate-600 hover:bg-white/80 hover:text-slate-900'
            }`}
          >
            Ofertas Laborales (RRHH)
          </button>

          <button
            onClick={() => setTab('auditoria')}
            className={`px-3.5 py-2 rounded-lg text-xs font-bold transition-all flex items-center gap-2 ${
              tab === 'auditoria'
                ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-xs'
                : 'text-slate-600 hover:bg-white/80 hover:text-slate-900'
            }`}
          >
            <span>Bitácora de Auditoría</span>
            {stats && (
              <span className={`px-2 py-0.5 rounded-full text-[10px] font-mono tabular-nums ${tab === 'auditoria' ? 'bg-white/20 text-white' : 'bg-white text-slate-700 border border-slate-200'}`}>
                {stats.auditoria.total_eventos}
              </span>
            )}
          </button>

          <button
            onClick={() => setTab('parametros')}
            className={`px-3.5 py-2 rounded-lg text-xs font-bold transition-all ${
              tab === 'parametros'
                ? 'bg-gradient-to-r from-[#0c2b45] to-[#006799] text-white shadow-xs'
                : 'text-slate-600 hover:bg-white/80 hover:text-slate-900'
            }`}
          >
            Parámetros Base
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {puedeCargaMasiva && (
            <button
              type="button"
              onClick={() => setModalCargaMasivaOpen(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold text-white bg-gradient-to-r from-[#0c2b45] to-[#006799] hover:opacity-95 rounded-xl shadow-xs transition-all cursor-pointer"
            >
              <svg className="w-3.5 h-3.5 text-sky-200 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
              </svg>
              <span>Carga Masiva CSV</span>
            </button>
          )}
          <Link
            href="/"
            className="px-3.5 py-2 text-xs font-semibold text-slate-700 bg-white hover:bg-slate-50 border border-slate-200/90 rounded-xl shadow-2xs transition-colors"
          >
            ← Resumen General
          </Link>
        </div>
      </div>

      {/* Pestaña Exclusiva Superusuario: Permisos de Acceso por Rol */}
      {tab === 'permisos' && esSuperusuario && (
        <PermisosRolesAdminPanel
          permisos={permisosRoles}
          loading={loadingPermisos}
          onTogglePermiso={handleTogglePermisoRol}
        />
      )}

      {/* Pestaña 1: Catálogo de Bonos Dinámico */}
      {tab === 'bonos' && (
        <CatalogoBonosAdmin
          bonos={bonos}
          sueldoBaseG15={sueldoBaseG15}
          loading={loadingBonos}
          onCrearBono={() => {
            setBonoSeleccionado(null);
            setModalBonoOpen(true);
          }}
          onEditarBono={(b) => {
            setBonoSeleccionado(b);
            setModalBonoOpen(true);
          }}
          onToggleActivo={handleToggleActivoBono}
          onEliminarBono={handleEliminarBono}
        />
      )}

      {/* Pestaña 2: Usuarios, Roles y Estado de Contraseñas */}
      {tab === 'usuarios' && (
        <GestionUsuariosTable
          usuarios={usuarios}
          loading={loadingUsuarios}
          onEditarUsuario={(u, modo = 'general') => {
            setModoModalUsuario(modo);
            setUsuarioSeleccionado(u);
          }}
          onAccionRapidaSeguridad={handleAccionRapidaSeguridad}
          onEliminarUsuario={handleEliminarUsuario}
          onNuevoUsuario={() => setModalCargaMasivaOpen(true)}
        />
      )}

      {/* Pestaña 2.5: Ofertas Laborales y Postulaciones (RRHH) */}
      {tab === 'ofertas' && (
        <OfertasLaboralesAdmin
          token={token}
          onSuccessMsg={(msg) => {
            setMensajeExito(msg);
            setTimeout(() => setMensajeExito(null), 5000);
          }}
        />
      )}

      {/* Pestaña 3: Bitácora de Auditoría Inmutable */}
      {tab === 'auditoria' && (
        <AuditLogViewer
          logs={auditLogs}
          loading={loadingLogs}
          onRefresh={cargarAuditLogs}
        />
      )}

      {/* Pestaña 4: Parámetros del Sistema */}
      {tab === 'parametros' && (
        <div className="space-y-6">
          {/* Panel Unificado de Configuración de Correo Real (SMTP) */}
          <form
            onSubmit={handleGuardarYProbarSmtp}
            className="bg-gradient-to-br from-slate-900 via-[#091e2e] to-slate-900 text-white p-6 rounded-2xl border border-slate-800 shadow-lg space-y-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-white/10 pb-3">
              <div>
                <span className="text-[10px] font-bold uppercase tracking-widest text-sky-400">
                  Despacho de Correos Reales a Internet (Gmail / Hotmail / Outlook)
                </span>
                <h2 className="text-base sm:text-lg font-extrabold text-white mt-0.5 inline-flex items-center gap-2">
                  <Mail className="w-4 h-4 text-sky-400" />
                  <span>Configuración de Casilla Emisora del Sistema (SMTP)</span>
                </h2>
                <p className="text-xs text-slate-300 mt-0.5">
                  Para que los correos lleguen al buzón real (ej: <code>fabian_07915@hotmail.com</code>), ingrese aquí la cuenta emisora y su Contraseña de Aplicación.
                </p>
              </div>
              <a
                href="https://myaccount.google.com/apppasswords"
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 border border-white/20 text-xs font-bold text-sky-300 transition"
              >
                <KeyRound className="w-3.5 h-3.5" />
                <span>Crear Contraseña de Aplicación Google (16 letras)</span>
                <ExternalLink className="w-3 h-3" />
              </a>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
              <div>
                <label className="block text-[11px] font-bold text-slate-300 mb-1">
                  1. Correo Emisor del Sistema (Gmail o Corporativo) *
                </label>
                <input
                  type="email"
                  required
                  value={smtpUser}
                  onChange={(e) => {
                    const val = e.target.value;
                    setSmtpUser(val);
                    if (val.toLowerCase().endsWith('@gmail.com')) setSmtpHost('smtp.gmail.com');
                    if (val.toLowerCase().includes('@hotmail.') || val.toLowerCase().includes('@outlook.')) {
                      setSmtpHost('smtp-mail.outlook.com');
                    }
                  }}
                  placeholder="tucorreo@gmail.com o notificaciones@tudominio.cl"
                  className="w-full px-3 py-2 rounded-xl bg-slate-800 border border-slate-700 text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                />
              </div>

              <div>
                <label className="block text-[11px] font-bold text-slate-300 mb-1">
                  2. Contraseña SMTP / Contraseña de Aplicación Google (16 letras) *
                </label>
                <input
                  type="password"
                  required
                  value={smtpPassword}
                  onChange={(e) => setSmtpPassword(e.target.value)}
                  placeholder="xxxx xxxx xxxx xxxx"
                  className="w-full px-3 py-2 rounded-xl bg-slate-800 border border-slate-700 text-white font-mono focus:outline-none focus:ring-2 focus:ring-sky-500"
                />
              </div>

              <div>
                <label className="block text-[11px] font-bold text-slate-300 mb-1">
                  3. Servidor y Puerto SMTP
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={smtpHost}
                    onChange={(e) => setSmtpHost(e.target.value)}
                    placeholder="smtp.gmail.com"
                    className="min-w-0 flex-1 px-3 py-2 rounded-xl bg-slate-800 border border-slate-700 text-white font-mono text-xs"
                  />
                  <input
                    type="text"
                    value={smtpPort}
                    onChange={(e) => setSmtpPort(e.target.value)}
                    placeholder="587"
                    className="w-20 flex-shrink-0 px-2 py-2 rounded-xl bg-slate-800 border border-slate-700 text-white font-mono text-center text-xs"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-emerald-300 mb-1">
                  4. Enviar correo de prueba a (tu bandeja de entrada):
                </label>
                <input
                  type="email"
                  required
                  value={smtpDestinatarioPrueba}
                  onChange={(e) => setSmtpDestinatarioPrueba(e.target.value)}
                  placeholder="fabian_07915@hotmail.com"
                  className="w-full px-3 py-2 rounded-xl bg-slate-800 border border-emerald-500/40 text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                />
              </div>
            </div>

            {resultadoSmtp && (
              <div
                className={`p-3.5 rounded-xl text-xs font-semibold border flex items-center gap-2 ${
                  resultadoSmtp.ok
                    ? 'bg-emerald-950/90 border-emerald-500/50 text-emerald-200'
                    : 'bg-rose-950/90 border-rose-500/50 text-rose-200'
                }`}
              >
                {resultadoSmtp.ok ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                ) : (
                  <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
                )}
                <span>{resultadoSmtp.msg}</span>
              </div>
            )}

            <div className="flex items-center justify-between gap-3 pt-1 flex-wrap">
              <p className="text-[11px] text-slate-400">
                Nota: Si usa Gmail, genere la clave de 16 letras en el botón superior derecho y péguela en el campo 2.
              </p>
              <button
                type="submit"
                disabled={probandoSmtp}
                className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-xl text-xs font-bold text-slate-950 bg-emerald-400 hover:bg-emerald-300 transition shadow-md cursor-pointer disabled:opacity-50"
              >
                <Send className="w-3.5 h-3.5" />
                <span>
                  {probandoSmtp
                    ? 'Probando conexión y enviando correo...'
                    : 'Guardar Todo y Enviar Correo de Prueba Ahora'}
                </span>
              </button>
            </div>
          </form>

          <div className="bg-white p-6 rounded-2xl border border-slate-200/80 shadow-sm space-y-4">
            <div>
              <h2 className="text-base font-bold text-slate-800">Parámetros Globales del Sistema</h2>
              <p className="text-xs text-slate-500">
                Modificación de bases imponibles y reglas operativas sin reiniciar contenedores ni modificar código.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {parametros.map((p) => (
                <div key={p.clave} className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-xs text-slate-800">{p.clave}</span>
                    <span className="text-[10px] text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded font-semibold">Activo</span>
                  </div>
                  <p className="text-xs text-slate-500">{p.descripcion || 'Sin descripción'}</p>
                  <div className="flex gap-2 pt-2">
                    <input
                      type={p.clave === 'SMTP_PASSWORD' ? 'password' : 'text'}
                      defaultValue={p.valor}
                      id={`param-${p.clave}`}
                      className="flex-1 px-3 py-1.5 text-xs bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-purple-500 font-mono"
                    />
                    <button
                      onClick={() => {
                        const input = document.getElementById(`param-${p.clave}`) as HTMLInputElement;
                        if (input) handleActualizarParametro(p.clave, input.value);
                      }}
                      className="px-3 py-1.5 text-xs font-bold text-white bg-purple-700 hover:bg-purple-800 rounded-lg transition"
                    >
                      Guardar
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Modal Editar Usuario, Estado y Seguridad de Contraseña */}
      <ModalEditarUsuario
        usuario={usuarioSeleccionado}
        modoInicial={modoModalUsuario}
        onClose={() => setUsuarioSeleccionado(null)}
        onSubmit={handleGuardarUsuario}
      />

      {/* Modal Crear / Editar Bono Dinámico */}
      <ModalCrearEditarBono
        bono={bonoSeleccionado}
        isOpen={modalBonoOpen}
        onClose={() => {
          setModalBonoOpen(false);
          setBonoSeleccionado(null);
        }}
        onSubmit={handleCrearEditarBono}
      />

      {/* Modal de Confirmación Explicativo al Eliminar Beneficio del Catálogo */}
      {bonoPorEliminar && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-rose-200 w-full max-w-md overflow-hidden animate-fade-in">
            <div className="px-6 py-4 bg-gradient-to-r from-rose-600 to-rose-700 text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Eliminar Beneficio del Catálogo</h3>
                <p className="text-[11px] text-rose-100 mt-0.5">
                  {bonoPorEliminar.codigo} • {bonoPorEliminar.porcentaje}% Grado 15
                </p>
              </div>
              <button
                type="button"
                disabled={eliminandoBono}
                onClick={() => setBonoPorEliminar(null)}
                className="text-white/80 hover:text-white text-lg font-bold cursor-pointer"
              >
                ×
              </button>
            </div>
            <div className="p-6 space-y-4 text-xs text-slate-700">
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-950 font-semibold">
                {bonoPorEliminar.nombre}
              </div>
              <p className="font-semibold text-slate-800">
                ¿Estás seguro de eliminar este beneficio? Al confirmar:
              </p>
              <ul className="list-disc pl-5 space-y-1.5 text-slate-600 leading-relaxed">
                <li>
                  Si no tiene solicitudes históricas de socios, será <strong>eliminado definitivamente</strong> del catálogo.
                </li>
                <li>
                  Si ya posee solicitudes asociadas, el sistema protegerá la trazabilidad contable impidiendo borrarlo (en ese caso debes desactivarlo con &ldquo;Ocultar&rdquo;).
                </li>
                <li>
                  La operación quedará registrada en la bitácora de auditoría.
                </li>
              </ul>
              <div className="pt-2 flex items-center justify-end gap-2 border-t border-slate-100">
                <button
                  type="button"
                  disabled={eliminandoBono}
                  onClick={() => setBonoPorEliminar(null)}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={eliminandoBono}
                  onClick={handleConfirmarEliminarBono}
                  className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {eliminandoBono ? 'Eliminando...' : 'Sí, Eliminar Beneficio'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal Carga Masiva de Socios y Cargas Familiares (Exclusivo 7 cuentas Muni Peralillo) */}
      <ModalCargaMasivaSocios
        isOpen={modalCargaMasivaOpen}
        onClose={() => setModalCargaMasivaOpen(false)}
        token={token}
        onSuccess={async () => {
          await cargarUsuarios();
          await cargarStats();
          await cargarAuditLogs();
        }}
      />
    </div>
  );
}
