import React, { useState, useEffect } from 'react';

export default function App() {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [jobs, setJobs] = useState([]);
  const [isAdmin, setIsAdmin] = useState(false);
  const [username, setUsername] = useState('');
  const [newUser, setNewUser] = useState('');
  const [loginEmail, setLoginEmail] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [registerMode, setRegisterMode] = useState(false);

  useEffect(() => {
    checkAuth();
  }, []);

  const checkAuth = async () => {
    try {
      const res = await fetch('/api/auth/me', { credentials: 'include' });
      if (res.ok) {
        const data = await res.json();
        setIsAdmin(data.role === 'admin');
        setUsername(data.email);
        fetchJobs();
        if (data.role === 'admin') fetchUsers();
      }
    } catch (err) {
      console.error('Auth check failed', err);
    }
  };

  const fetchJobs = async () => {
    try {
      const res = await fetch('/api/jobs', { credentials: 'include' });
      if (res.ok) {
        const data = await res.json();
        setJobs(data.jobs || []);
      }
    } catch (err) {
      console.error('Fetch jobs error', err);
    }
  };

  const fetchUsers = async () => {
    try {
      const res = await fetch('/api/admin/users', { credentials: 'include' });
      if (res.ok) {
        const data = await res.json();
        setUsers(data.users || []);
      }
    } catch (err) {
      console.error('Fetch users error', err);
    }
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    try {
      const endpoint = registerMode ? '/api/auth/register' : '/api/auth/login';
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ email: loginEmail, password: loginPassword })
      });
      const data = await res.json();
      if (data.success) {
        setIsAdmin(data.user.role === 'admin');
        setUsername(data.user.email);
        fetchJobs();
      } else {
        alert(data.detail || 'Login failed');
      }
    } catch (err) {
      alert('Connection error - backend may not be running');
    }
  };

  const handleLogout = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
    setIsAdmin(false);
    setUsername('');
    setJobs([]);
  };

  const handleCreateUser = async () => {
    if (!newUser) return;
    try {
      await fetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ email: newUser, password: 'temp1234', role: 'user' })
      });
      setNewUser('');
      fetchUsers();
    } catch (err) {
      console.error('Create user error', err);
      alert('Connection error - backend may not be running');
    }
  };

  // Login/Register screen
  if (!username) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50 p-4">
        <div className="bg-white p-6 rounded-lg shadow-sm max-w-md w-full">
          <h1 className="text-2xl font-bold text-center mb-2">AmanAgent OS</h1>
          <p className="text-gray-500 text-center mb-6">
            {registerMode ? 'Create your account' : 'Sign in to your dashboard'}
          </p>

          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label className="block text-sm font-medium mb-1">Email</label>
              <input
                type="email"
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
                required
                className="w-full border rounded p-2 focus:ring-2 focus:ring-blue-500"
                placeholder="you@example.com"
              />
            </div>
            <div>
              <label className="block text-sm font-medium mb-1">Password</label>
              <input
                type="password"
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                required
                className="w-full border rounded p-2 focus:ring-2 focus:ring-blue-500"
                placeholder="••••••••"
              />
            </div>
            <button
              type="submit"
              className="w-full bg-blue-600 text-white py-2 rounded hover:bg-blue-700 font-medium"
            >
              {registerMode ? 'Register' : 'Sign In'}
            </button>
          </form>

          <p className="mt-4 text-center text-sm text-gray-500">
            {registerMode ? 'Already have an account? ' : "Don't have an account? "}
            <button
              onClick={() => setRegisterMode(!registerMode)}
              className="text-blue-600 hover:underline"
            >
              {registerMode ? 'Sign In' : 'Register'}
            </button>
          </p>
        </div>
      </div>
    );
  }

  // Main Dashboard
  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white border-b shadow-sm px-6 py-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold text-gray-800">AmanAgent OS</h1>
        <div className="flex items-center gap-4">
          <span className="text-gray-600">
            {username} {isAdmin && <span className="text-xs bg-red-100 text-red-700 px-2 py-0.5 rounded-full ml-1">ADMIN</span>}
          </span>
          <button
            onClick={handleLogout}
            className="text-sm text-gray-500 hover:text-gray-800 border px-3 py-1 rounded"
          >
            Sign Out
          </button>
        </div>
      </header>

      <nav className="bg-white border-b px-6">
        <div className="flex gap-4">
          <button
            onClick={() => setActiveTab('dashboard')}
            className={`py-2 px-1 border-b ${activeTab === 'dashboard' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500'}`}
          >
            Dashboard
          </button>
          {isAdmin && (
            <button
              onClick={() => setActiveTab('users')}
              className={`py-2 px-1 border-b ${activeTab === 'users' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500'}`}
            >
              Admin Portal
            </button>
          )}
        </div>
      </nav>

      <main className="p-4 max-w-2xl mx-auto">
        {activeTab === 'dashboard' && (
          <div>
            <h2 className="text-xl font-bold mb-4">Your Jobs</h2>
            {jobs.length === 0 ? (
              <p className="text-gray-500">No jobs yet. Use the job engine to discover roles.</p>
            ) : (
              <div className="space-y-3">
                {jobs.map((job) => (
                  <div key={job.id} className="p-3 bg-white rounded shadow-sm border">
                    <h3 className="font-medium text-sm truncate">{job.company} — {job.title}</h3>
                    <p className="text-xs text-gray-500 truncate">{job.location}</p>
                    <span className="text-xs px-1 py-0.5 rounded bg-gray-100 text-gray-600">{job.status}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === 'users' && isAdmin && (
          <div>
            <h2 className="text-xl font-bold mb-4">Admin Portal — Users</h2>
            <div className="mb-4 p-4 bg-white rounded shadow-sm border">
              <label className="block text-sm font-medium mb-2">Create New User</label>
              <div className="flex gap-2">
                <input
                  type="email"
                  value={newUser}
                  onChange={(e) => setNewUser(e.target.value)}
                  placeholder="user@example.com"
                  className="flex-1 border rounded p-2"
                />
                <button
                  onClick={handleCreateUser}
                  className="bg-purple-600 text-white px-3 py-1.5 rounded hover:bg-purple-700 text-sm"
                >
                  Create
                </button>
              </div>
            </div>

            <h3 className="font-semibold mb-3">All Users ({users.length})</h3>
            {users.length === 0 ? (
              <p className="text-gray-500">No users yet.</p>
            ) : (
              <div className="space-y-1">
                {users.map((user) => (
                  <div key={user.id} className="p-2 bg-white rounded border flex justify-between items-center">
                    <span className="font-medium text-sm">{user.email}</span>
                    <span className="text-xs px-1.5 py-0.5 rounded-full ${user.role === 'admin' ? 'bg-red-100 text-red-700' : 'bg-gray-100 text-gray-600'}">
                      {user.role}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}