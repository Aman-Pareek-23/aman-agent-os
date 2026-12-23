// API base URL
// - In dev, Vite proxies /api -> backend (see vite.config.js)
// - In production (GitHub Pages), VITE_BACKEND_URL must be set as secret
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';

export function apiUrl(path) {
  // path like '/api/auth/login'
  if (BACKEND_URL) {
    return `${BACKEND_URL.replace(/\/$/, '')}${path}`;
  }
  return path;
}

export async function apiFetch(path, options = {}) {
  const opts = {
    credentials: 'include',
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
  };
  
  try {
    const res = await fetch(apiUrl(path), opts);
    return res;
  } catch (err) {
    // Network error - return a synthetic response
    return new Response(JSON.stringify({ 
      success: false, 
      error: 'Cannot connect to server. Make sure the backend is running.' 
    }), {
      status: 503,
      headers: { 'Content-Type': 'application/json' }
    });
  }
}