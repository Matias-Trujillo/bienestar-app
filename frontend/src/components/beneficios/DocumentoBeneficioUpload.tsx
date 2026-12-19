'use client';

// Componente reutilizable para subir respaldos PDF o imagen (máx. 10 MB) con arrastrar y soltar.

import React, { useId, useRef, useState } from 'react';
import { CheckCircle2, FileText, Trash2, UploadCloud } from 'lucide-react';

const MAX_BYTES = 10 * 1024 * 1024; // 10 MB
const EXT_PERMITIDAS = ['.pdf', '.jpg', '.jpeg', '.png', '.webp'];

interface DocumentoBeneficioUploadProps {
  titulo: string;
  archivo: File | null;
  onChange: (file: File | null) => void;
  requerido?: boolean;
  ayuda?: string;
}

function formatearTamano(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

// Componente reutilizable (SRP) para adjuntar respaldos de beneficios abriendo el explorador de archivos nativo o arrastrando el archivo.
export const DocumentoBeneficioUpload: React.FC<DocumentoBeneficioUploadProps> = ({
  titulo,
  archivo,
  onChange,
  requerido = false,
  ayuda = 'PDF, JPG, PNG o WebP • Máximo 10 MB',
}) => {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const [errorLocal, setErrorLocal] = useState<string | null>(null);

  const validarYAsignar = (file: File | null) => {
    setErrorLocal(null);
    if (!file) {
      onChange(null);
      return;
    }
    const lower = file.name.toLowerCase();
    const extValida = EXT_PERMITIDAS.some((ext) => lower.endsWith(ext));
    if (!extValida) {
      setErrorLocal('Formato no permitido. Selecciona un archivo PDF, JPG, PNG o WebP.');
      return;
    }
    if (file.size <= 0) {
      setErrorLocal('El archivo seleccionado está vacío.');
      return;
    }
    if (file.size > MAX_BYTES) {
      setErrorLocal('El archivo supera el límite máximo permitido de 10 MB.');
      return;
    }
    onChange(file);
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    validarYAsignar(file);
    // Permitir volver a elegir el mismo archivo si el usuario lo quita
    e.target.value = '';
  };

  const handleDrop = (e: React.DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setArrastrando(false);
    const file = e.dataTransfer.files?.[0] || null;
    validarYAsignar(file);
  };

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="font-bold text-slate-700 text-xs">
          {titulo} {requerido && <span className="text-rose-600">*</span>}
        </span>
        {archivo && (
          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-[#166534]">
            <CheckCircle2 className="w-3.5 h-3.5" />
            Archivo listo
          </span>
        )}
      </div>

      <input
        ref={inputRef}
        id={inputId}
        type="file"
        accept=".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp"
        onChange={handleInputChange}
        className="hidden"
      />

      {archivo ? (
        <div className="p-3.5 rounded-xl border-2 border-emerald-300 bg-emerald-50/70 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-emerald-100 text-[#166534] flex items-center justify-center shrink-0">
              <FileText className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <p className="text-xs font-bold text-slate-900 truncate" title={archivo.name}>
                {archivo.name}
              </p>
              <p className="text-[11px] text-emerald-800">
                {formatearTamano(archivo.size)} • Listo para subir al servidor
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              className="px-3 py-1.5 rounded-lg text-[11px] font-bold text-[#006799] bg-white hover:bg-sky-50 border border-sky-200 transition cursor-pointer"
            >
              Cambiar
            </button>
            <button
              type="button"
              onClick={() => validarYAsignar(null)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-bold text-rose-700 bg-white hover:bg-rose-50 border border-rose-200 transition cursor-pointer"
              title="Quitar archivo adjunto"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Quitar</span>
            </button>
          </div>
        </div>
      ) : (
        <label
          htmlFor={inputId}
          onDragOver={(e) => {
            e.preventDefault();
            setArrastrando(true);
          }}
          onDragLeave={() => setArrastrando(false)}
          onDrop={handleDrop}
          className={`block p-4 rounded-xl border-2 border-dashed text-center cursor-pointer transition-all ${
            arrastrando
              ? 'border-[#006799] bg-sky-50/80'
              : 'border-slate-300 bg-slate-50/70 hover:border-[#006799] hover:bg-sky-50/40'
          }`}
        >
          <div className="flex flex-col items-center gap-1.5">
            <div className="w-10 h-10 rounded-xl bg-sky-100/80 text-[#006799] flex items-center justify-center">
              <UploadCloud className="w-5 h-5" />
            </div>
            <p className="text-xs font-bold text-slate-800">
              Haz clic aquí para seleccionar tu archivo o arrástralo
            </p>
            <p className="text-[11px] text-slate-500">{ayuda}</p>
            <span className="mt-1 inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-white border border-slate-300 text-[11px] font-bold text-[#0c2b45] shadow-2xs">
              Examinar archivos...
            </span>
          </div>
        </label>
      )}

      {errorLocal && (
        <p className="text-[11px] font-semibold text-rose-600">{errorLocal}</p>
      )}
    </div>
  );
};
