/**
 * Cliente HTTP base para interactuar con la API en FastAPI.
 */
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1';

// Misma clave que usa AuthContext para guardar el token de sesión
const TOKEN_STORAGE_KEY = 'bienestar_token';

/** Convierte el cuerpo de error de FastAPI (`detail` string o lista de validaciones) en texto legible. */
function extraerMensajeError(body: string, fallback: string): string {
  if (!body) return fallback;
  try {
    const parsed = JSON.parse(body);
    const detail = parsed?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d: { msg?: string; loc?: (string | number)[] }) => {
          const campo = d.loc?.[d.loc.length - 1];
          const msg = (d.msg || '').replace(/^Value error, /, '');
          return campo ? `${campo}: ${msg}` : msg;
        })
        .join(' | ');
    }
  } catch {
    // El cuerpo no es JSON: se devuelve tal cual
  }
  return body;
}

// Función principal de comunicación con el backend FastAPI: arma la URL, inyecta el JWT guardado en localStorage
// y transforma los errores HTTP (400/422/403) en mensajes legibles para mostrarlos en pantalla.
export async function fetchFromApi<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const url = `${API_BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;

  const defaultHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
  };

  // Adjuntar automáticamente el token de sesión (en el navegador)
  if (typeof window !== 'undefined') {
    const token = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (token) defaultHeaders['Authorization'] = `Bearer ${token}`;
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...options,
      headers: {
        ...defaultHeaders,
        ...((options.headers as Record<string, string>) || {}),
      },
    });
  } catch (err: unknown) {
    const errorMsg = err instanceof Error ? err.message : String(err);
    if (errorMsg === 'Failed to fetch') {
      throw new Error('No se pudo establecer conexión con el servidor (verifique la red o que el backend esté activo).');
    }
    throw err;
  }

  if (!response.ok) {
    const errorBody = await response.text();
    throw new Error(extraerMensajeError(errorBody, `Error en API (${response.status}): ${response.statusText}`));
  }

  return response.json();
}

// Variante multipart/form-data para subir archivos reales (boletas PDF, certificados y decretos) sin forzar Content-Type JSON.
export async function subirArchivoApi<T>(endpoint: string, formData: FormData): Promise<T> {
  const url = `${API_BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  const headers: Record<string, string> = {};

  if (typeof window !== 'undefined') {
    const token = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (token) headers['Authorization'] = `Bearer ${token}`;
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'POST',
      headers,
      body: formData,
    });
  } catch (err: unknown) {
    const errorMsg = err instanceof Error ? err.message : String(err);
    if (errorMsg === 'Failed to fetch') {
      throw new Error('No se pudo transferir el archivo al servidor (error de conexión de red).');
    }
    throw err;
  }

  if (!response.ok) {
    const errorBody = await response.text();
    throw new Error(extraerMensajeError(errorBody, `Error en subida de archivo (${response.status})`));
  }

  return response.json();
}

export interface TransferProgress {
  loaded: number;
  total: number;
  percent: number | null;
  fase: 'transfiriendo' | 'procesando';
}

export function formatBytesCompact(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return '';
  if (bytes < 1024 * 1024) {
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Sube un FormData reportando progreso porcentual real (XMLHttpRequest). */
export function subirArchivoConProgresoApi<T>(
  endpoint: string,
  formData: FormData,
  onProgress?: (progress: TransferProgress) => void
): Promise<T> {
  const url = `${API_BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url, true);

    if (typeof window !== 'undefined') {
      const token = localStorage.getItem(TOKEN_STORAGE_KEY);
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    }

    xhr.upload.onprogress = (evt) => {
      if (!onProgress) return;
      if (evt.lengthComputable && evt.total > 0) {
        const pct = Math.min(100, Math.round((evt.loaded / evt.total) * 100));
        onProgress({
          loaded: evt.loaded,
          total: evt.total,
          percent: pct,
          fase: pct >= 100 ? 'procesando' : 'transfiriendo',
        });
      } else {
        onProgress({ loaded: evt.loaded, total: 0, percent: null, fase: 'transfiriendo' });
      }
    };

    xhr.upload.onload = () => {
      if (onProgress) {
        onProgress({ loaded: 0, total: 0, percent: 100, fase: 'procesando' });
      }
    };

    xhr.onload = () => {
      const body = xhr.responseText || '';
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(body) as T);
        } catch {
          reject(new Error('Respuesta inesperada del servidor al procesar la solicitud.'));
        }
      } else {
        reject(new Error(extraerMensajeError(body, `Error en subida de archivo (${xhr.status})`)));
      }
    };

    xhr.onerror = () => {
      reject(new Error('No se pudo transferir el archivo al servidor (error de conexión de red).'));
    };

    xhr.send(formData);
  });
}

/** Descarga un archivo binario como Blob reportando progreso real en MB y porcentaje. */
export function descargarArchivoConProgresoApi(
  endpoint: string,
  onProgress?: (progress: TransferProgress) => void,
  tokenOverride?: string | null,
  expectedTotalBytes?: number | null
): Promise<{ blob: Blob; contentType: string }> {
  const url = `${API_BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('GET', url, true);
    xhr.responseType = 'blob';

    const token =
      tokenOverride ??
      (typeof window !== 'undefined' ? localStorage.getItem(TOKEN_STORAGE_KEY) : null);
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);

    xhr.onprogress = (evt) => {
      if (!onProgress) return;
      const total = evt.lengthComputable && evt.total > 0 ? evt.total : expectedTotalBytes || 0;
      const pct = total > 0 ? Math.min(99, Math.round((evt.loaded / total) * 100)) : null;
      onProgress({
        loaded: evt.loaded,
        total,
        percent: pct,
        fase: 'transfiriendo',
      });
    };

    xhr.onload = async () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        const blob = xhr.response as Blob;
        const contentType = xhr.getResponseHeader('Content-Type') || blob.type || 'application/pdf';
        if (onProgress) {
          onProgress({ loaded: blob.size, total: blob.size, percent: 100, fase: 'procesando' });
        }
        resolve({ blob, contentType });
      } else {
        let msg = `No se pudo descargar el archivo (${xhr.status}).`;
        try {
          const text = await (xhr.response as Blob).text();
          msg = extraerMensajeError(text, msg);
        } catch {
          // conservar fallback
        }
        reject(new Error(msg));
      }
    };

    xhr.onerror = () => {
      reject(new Error('Error de red al descargar el archivo. Intente nuevamente.'));
    };

    xhr.send();
  });
}
