import React, { useState, useEffect } from 'react';

export default function App() {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [jobs, setJobs] = useState([]);
  const [users, setUsers] = useState([]);
  const [isAdmin, setIsAdmin] = useState(false);
  const [username, setUsername] = useState('');
  const [sessionToken, setSessionToken] = useState('');
  const [storyText, setStoryText] = useState('');
  const [storyImages, setStoryImages] = useState([]);
  const [newUser, setNewUser] = useState('');
  const [showLogin, setShowLogin] = useState(false);

  // Check auth status on mount
  useEffect(() => {
    checkAuth();
  }, []);

  const checkAuth = async () => {
    try {
      const res = await fetch('/api/auth/status', {
        credentials: 'include'  // send cookies
      });
      const data = await res.json();
      setIsAdmin(data.isAdmin || false);
      setUsername(data.username || '');
      
      if (data.authenticated) {
        // Fetch jobs for this user
        fetchJobs();
      }
    } catch (err) {
      console.error('Auth check failed', err);
    }
  };

  const fetchJobs = async () => {
    try {
      const res = await fetch('/api/jobs', {
        credentials: 'include'
      });
      const data = await res.json();
      setJobs(data.jobs || []);
    } catch (err) {
      console.error('Failed to fetch jobs', err);
    }
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    const formData = new FormData(e.target);
    const username = formData.get('username');
    const password = formData.get('password');
    
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
        credentials: 'include'  // IMPORTANT: send cookies
      });
      const data = await res.json();
      if (data.success) {
        setSessionToken(data.user.username);
        setIsAdmin(data.user.role === 'admin');
        setUsername(data.user.username);
        checkAuth(); // refresh state
      } else {
        alert('Login failed: ' + (data.message || 'Invalid credentials'));
      }
    } catch (err) {
      console.error('Login error', err);
      alert('Login failed. Check console.');
    }
  };

  const handleLogout = async () => {
    try {
      await fetch('/api/auth/logout', {
        method: 'POST',
        credentials: 'include'
      });
      setIsAdmin(false);
      setUsername('');
      setJobs([]);
    } catch (err) {
      console.error('Logout error', err);
    }
  };

  const handleApply = async (jobId) => {
    if (!isAdmin) {
      alert('Only admin can apply to jobs');
      return;
    }
    try {
      const res = await fetch('/api/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: jobId }),
        credentials: 'include'
      });
      const data = await res.json();
      if (data.success) {
        alert('Job applied successfully!');
        fetchJobs(); // refresh list
      } else {
        alert('Apply failed: ' + (data.message || 'Unknown error'));
      }
    } catch (err) {
      console.error('Apply error', err);
      alert('Apply failed');
    }
  };

  const handleCreateUser = async () => {
    if (!isAdmin) {
      alert('Admin only');
      return;
    }
    try {
      const res = await fetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: newUser, role: 'user' }),
        credentials: 'include'
      });
      const data = await res.json();
      if (data.success) {
        alert('User created: ' + newUser);
        setNewUser('');
        fetchUsers();
      } else {
        alert('Failed to create user: ' + (data.message || 'Unknown error'));
      }
    } catch (err) {
      console.error('Create user error', err);
      alert('Failed to create user');
    }
  };

  const fetchUsers = async () => {
    if (!isAdmin) return;
    try {
      const res = await fetch('/api/admin/users', {
        credentials: 'include'
      });
      const data = await res.json();
      setUsers(data.users || []);
    } catch (err) {
      console.error('Fetch users error', err);
    }
  };

  // Tab switching
  const setTab = (tab: string) => {
    setActiveTab(tab);
    if (tab === 'dashboard') {
      fetchJobs();
    } else if (tab === 'users') {
      fetchUsers();
    }
  };

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Auth Overlay if not logged in */}
      { !isAdmin && !username ? (
        <div className="min-h-screen flex items-center justify-center p-4">
          <div className="bg-white p-8 rounded shadow max-w-md w-full">
            <h2 className="text-2xl font-bold mb-4">Welcome to AmanAgent OS</h2>
            <p className="text-gray-600 mb-6">Please log in to access the job application dashboard.</p>
            
            <form onSubmit={handleLogin} className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-2">Email</label>
                <input 
                  type="email" 
                  name="username" 
                  required
                  className="w-full border p-2 rounded"
                  placeholder="Enter your email"
                />
              </div>
              <div>
                <label className="block text-sm font-medium mb-2">Password</label>
                <input 
                  type="password" 
                  name="password" 
                  required
                  className="w-full border p-2 rounded"
                  placeholder="Enter your password"
                />
              </div>
              <button 
                type="submit"
                className="w-full bg-blue-600 text-white py-2 rounded hover:bg-blue-700"
              >
                Sign In
              </button>
            </form>
            <p className="mt-4 text-sm text-gray-500">
              <a href="https://keyword-mega-raised-approximately.trycloudflare.com/" target="_blank">Or visit the live demo</a>
            </p>
          </div>
        </div>
      ) : null}

      {/* Main App UI after login */}
      {isAdmin || username ? (
        <header className="bg-white border-b shadow flex items-center px-6 py-4">
          <h1 className="text-2xl font-bold">AmanAgent OS</h1>
          
          <div className="ml-auto flex items-center gap-4">
            <span className="text-gray-700">
              Welcome, {username}
            </span>
            
            { isAdmin ? (
              <div className="hidden sm:block">
                <button 
                  onClick={() => setTab('users')}
                  className="text-sm text-blue-600 hover:text-blue-800"
                >
                  Admin Portal
                </button>
              </div>
            ) : null}
            
            <button 
              onClick={handleLogout}
              className="text-sm text-gray-600 hover:text-gray-800"
            >
              Sign Out
            </button>
          </div>
        </header>

        <main className="p-6">
          <div className="bg-white rounded-lg shadow p-6 mb-6">
            <h2 className="text-xl font-bold mb-4">Dashboard</h2>
            
            {activeTab === 'dashboard' && jobs.length === 0 && isAdmin && !username ? (
              <p className="text-gray-500">No jobs found. Use the job engine to discover roles.</p>
            ) : null}

            {jobs.map((job) => (
              <div key={job.id} className="p-4 mb-3 bg-white rounded shadow-sm">
                <h3 className="font-medium">{job.company} - {job.title}</h3>
                <p className="text-sm text-gray-500">{job.location}</p>
                <p className="text-xs text-gray-400">{job.status}</p>
                {isAdmin && (
                  <button 
                    onClick={() => handleApply(job.id)}
                    className="mt-2 bg-green-500 text-white px-3 py-1 rounded hover:bg-green-600"
                  >
                    Apply Now
                  </button>
                )}
              </div>
            ))}
          </div>

          {/* Admin Portal Tab */}
          {activeTab === 'users' && (
            <div className="mt-6">
              <h3 className="text-xl font-bold mb-4">Admin Portal</h3>
              
              <div className="mb-4">
                <label className="block text-sm font-medium mb-2">Create New User</label>
                <input 
                  type="text" 
                  value={newUser}
                  onChange={(e) => setNewUser(e.target.value)}
                  placeholder="Username"
                  className="w-full border p-2 rounded"
                />
                <button 
                  onClick={handleCreateUser}
                  className="mt-2 bg-purple-600 text-white px-4 py-1 rounded hover:bg-purple-700"
                >
                  Create User
                </button>
              </div>

              <h4 className="text-semibold mb-3">Current Users</h4>
              {users.map((user) => (
                <div key={user.id} className="p-3 bg-gray-50 rounded mb-2">
                  <span className="font-medium">{user.username}</span>
                  <span className="text-gray-500 ml-auto">Role: {user.role}</span>
                </div>
              ))}
            </div>
          )}

          {/* Story/Image Tab */}
          {activeTab === 'stories' && (
            <div className="mt-6">
              <h3 className="text-xl font-bold mb-4">Story to Image</h3>
              <p className="text-gray-500 mb-4">Enter a story and generate scene images.</p>
              
              <textarea
                placeholder="Enter your story here..."
                value={storyText}
                onChange={(e) => setStoryText(e.target.value)}
                className="w-full p-3 border rounded h-40 mb-4"
              ></textarea>
              
              <button 
                onClick={() => console.log('Generate scenes')}
                className="bg-orange-500 text-white px-4 py-2 rounded hover:bg-orange-600"
              >
                Generate Scenes & Images
              </button>
              
              {storyImages.length > 0 && (
                <div className="mt-4 grid grid-cols-2 gap-4">
                  {storyImages.map((img, i) => (
                    <img key={i} src={img} alt="Generated" className="rounded w-full" />
                  ))}
                </div>
              )}
            </div>
          )}
        </main>
      ) : null}
    </div>
  );
}