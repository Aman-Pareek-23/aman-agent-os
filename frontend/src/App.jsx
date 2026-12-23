import React, { useState, useEffect } from 'react';
import { apiFetch } from './api';
import { Link } from 'react-router-dom';

export default function App() {
  const [user, setUser] = useState(null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [isRegister, setIsRegister] = useState(false);

  useEffect(() => {
    checkAuth();
  }, []);

  const checkAuth = async () => {
    try {
      const res = await apiFetch('/api/auth/me');
      if (res.ok) {
        const data = await res.json();
        setUser(data.user);
      }
    } catch {
      // Not logged in
    }
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json();
      if (data.success) {
        // Set cookie and redirect
        document.cookie = `session_token=${data.token}; path=/; max-age=604800; SameSite=None; Secure`;
        setUser(data.user);
        window.location.href = '/aman-agent-os/dashboard.html';
      } else {
        setError(data.detail || 'Login failed');
      }
    } catch (err) {
      setError('Connection error - backend may not be running');
    } finally {
      setLoading(false);
    }
  };

  const handleRegister = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await apiFetch('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({ email, password, full_name: email.split('@')[0] }),
      });
      const data = await res.json();
      if (data.success) {
        document.cookie = `session_token=${data.token}; path=/; max-age=604800; SameSite=None; Secure`;
        setUser(data.user);
        window.location.href = '/aman-agent-os/dashboard.html';
      } else {
        setError(data.detail || 'Registration failed');
      }
    } catch (err) {
      setError('Connection error - backend may not be running');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gray-900 text-white p-4 md:p-8">
      <div className="max-w-md mx-auto bg-white/5 rounded-xl backdrop-blur-md p-6">
        {user ? (
          <div className="text-center mb-6">
            <h1 className="text-3xl font-bold mb-2">Welcome, {user.email || user.name}</h1>
            <p className="text-sm text-gray-300">AmanAgent OS</p>
            <button 
              onClick={() => {
                document.cookie = 'session_token=; path=/; max-age=0; SameSite=None; Secure';
                setUser(null);
                window.location.href = '/aman-agent-os/';
            }}
            className="mt-4 text-red-400 hover:underline">
              Logout
            </button>
          </div>
        ) : (
          <div>
            <h1 className="text-2xl font-bold text-center mb-6 text-white">AmanAgent OS</h1>
            
            {error && (
              <div className="bg-red-500/20 border border-red-500 rounded-md p-4 mb-4 text-red-300 text-center mb-6">
                {error}
              </div>
            )}

            <form onSubmit={isRegister ? handleRegister : handleLogin} className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-2 email-label">Email</label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  className="w-full bg-gray-800 border border-gray-600 rounded-md p-3 text-white focus:outline-none focus:border-primary"
                />
              </div>

              <div>
                <label className="block text-sm font-medium mb-2">Password</label>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  className="w-full bg-gray-800 border border-gray-600 rounded-md p-3 text-white focus:outline-none focus:border-primary"
                />
              </div>

              <div>
                <button
                  type="submit"
                  className={`w-full px-4 py-2 rounded-md font-medium transition-colors ${loading ? 'opacity-50 cursor-not-allowed' : 'bg-primary text-white hover:bg-purple-600'}`}
                  disabled={loading}
                >
                  {loading ? 'Loading...' : (isRegister ? 'Register' : 'Login')}
                </button>
              </div>

              <div className="text-center text-sm mt-4">
                <span className="cursor-pointer text-primary hover:underline" onClick={() => setIsRegister(false)}>
                  Already have an account?
                </span>
                <span className="cursor-pointer text-primary hover:underline ml-2" onClick={() => setIsRegister(true)}>
                  Register
                </span>
              </div>
            </form>
          </div>
        )}
      </div>
    </div>
  );
}