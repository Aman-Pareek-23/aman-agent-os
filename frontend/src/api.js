// API base URL resolution:
// - In dev (local Vite), Vite proxies /api -> backend (see vite.config.js)
// - In production (GitHub Pages), we read VITE_BACKEND_URL from env at build time
// - If not set, we fallback to reading from window config or use relative paths
// 
// CRITICAL: For GitHub Pages, set VITE_BACKEND_URL secret in repo settings,
// then rebuild the frontend. The value should be your Render.com URL, e.g.:
//   https://your-app.onrender.com
//
// Without this, the frontend will fail with connection errors.

// Read from env at build time (Vite replaces import.meta.env.VITE_BACKEND_URL)
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

export function apiUrl(path) {
  // path like '/api/auth/login'
  if (BACKEND_URL) {
    return `${BACKEND_URL.replace(/\/$/, '')}${path}`;
  }
  // Fallback: relative path - will use whatever domain the page is served from
  // This works if the backend is on the same domain via proxy/reverse proxy
  return path;
}

export async function apiFetch(path, options = {}) {
  const opts = {
    credentials: 'include',  // Send cookies/session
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
    console.error('API fetch error for', apiUrl(path), err);
    throw err;
  }
}