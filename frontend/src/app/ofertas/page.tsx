'use client';

// Portal de Ofertas Laborales municipales para consulta y postulación de vecinos.

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Briefcase, ShieldAlert } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { OfertasLaboralesAdmin } from '@/components/admin/OfertasLaboralesAdmin';

const ROLES_GESTION_RRHH = [
  'presidente',
  'secretario',
  'tesorero',
  'admin',
  'auditor',
  'superusuario',
];

export default function OfertasLaboralesPage() {
  const router = useRouter();
  const { user, token, isAdminView, isLoading } = useAuth();
  const [mensajeExito, setMensajeExito] = useState<string | null>(null);

  const esGestorRRHH = Boolean(
    isAdminView && user && (user.isSuperuser || ROLES_GESTION_RRHH.includes(user.rol))
  );
  const puedeGestionarOfertas = Boolean(
    isAdminView && user && (user.isSuperuser || user.rol !== 'auditor')
  );

  // Guardia estricta de ruta: Socios y cuentas en Vista Usuario no pueden acceder a /ofertas
  useEffect(() => {
    if (!isLoading && !esGestorRRHH) {
      router.replace('/');
    }
  }, [isLoading, esGestorRRHH, router]);

  if (isLoading || !esGestorRRHH) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200/90 p-10 text-center space-y-3 max-w-lg mx-auto mt-10 shadow-xs">
        <div className="w-12 h-12 rounded-2xl bg-amber-50 border border-amber-200 text-amber-600 flex items-center justify-center mx-auto">
          <ShieldAlert className="w-6 h-6" />
        </div>
        <h2 className="text-base font-bold text-slate-900">
          Módulo exclusivo de Administración / RRHH
        </h2>
        <p className="text-xs text-slate-500">
          Las postulaciones de &ldquo;Trabaja con nosotros&rdquo; están disponibles en la pantalla
          pública de inicio de sesión. Redirigiendo a tu Hoja de Socio...
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6 animate-fade-in min-w-0">
      {/* Cabecera Institucional */}
      <div className="hero-institutional">
        <div className="h-1.5 w-full bg-gradient-to-r from-[#006799] via-[#78a200] via-[#cfa145] to-[#d94e28]" />
        <div className="p-6 sm:p-7 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <span className="inline-flex items-center gap-1.5 px-3 py-0.5 rounded-full text-[11px] font-bold uppercase tracking-wider bg-white/10 text-amber-200 border border-white/15">
              <Briefcase className="w-3.5 h-3.5" />
              <span>Vecino y Nuevo Talento • Ley N° 21.015</span>
            </span>
            <h1 className="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
              Gestión de Ofertas Laborales y Postulantes
            </h1>
            <p className="text-xs sm:text-sm text-slate-300 max-w-2xl">
              Publica convocatorias vigentes para vecinos de Peralillo, administra el estado de las
              vacantes y revisa los currículums recibidos desde &ldquo;Trabaja con nosotros&rdquo;.
            </p>
          </div>
        </div>
      </div>

      {mensajeExito && (
        <div className="p-4 text-xs bg-emerald-50 text-[#166534] border border-emerald-200 rounded-2xl font-bold shadow-2xs">
          ✓ {mensajeExito}
        </div>
      )}

      <OfertasLaboralesAdmin
        token={token}
        canManage={puedeGestionarOfertas}
        onSuccessMsg={(msg) => {
          setMensajeExito(msg);
          setTimeout(() => setMensajeExito(null), 5000);
        }}
      />
    </div>
  );
}
