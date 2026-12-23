import React, { useState, useEffect } from 'react';
import { apiFetch } from '../api';
import { useNavigate } from 'react-router-dom';

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'discover', label: 'Discover' },
  { id: 'chat', label: 'Chat' },
  { id: 'resume', label: 'Resume' },
  { id: 'video', label: 'Video' },
  { id: 'social', label: 'Social' },
];

export default function Dashboard() {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [tab, setTab] = useState('overview');
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState('');

  // discover
  const [company, setCompany] = useState('');
  const [results, setResults] = useState([]);

  // chat
  const [chat, setChat] = useState([]);
  const [chatInput, setChatInput] = useState('');

  // resume
  const [resume, setResume] = useState('');

  useEffect(() => {
    (async () => {
      try {
        const res = await apiFetch('/api/auth/me');
        if (!res.ok) return navigate('/');
        const data = await res.json();
        setUser(data.user);
        loadJobs();
      } catch {
        navigate('/');
      }
    })();
  }, []);

  const loadJobs = async () => {
    try {
      const res = await apiFetch('/api/jobs');
      if (res.ok) {
        const data = await res.json();
        setJobs(data.jobs || []);
      }
    } catch {}
  };

  const discover = async () => {
    if (!company.trim()) return;
    setLoading(true);
    setNotice('');
    try {
      const res = await apiFetch('/api/discover', {
        method: 'POST',
        body: JSON.stringify({ company: company.trim() }),
      });
      const data = await res.json();
      setResults(data.jobs || []);
      if (!data.jobs?.length) setNotice('No jobs found for that company.');
    } catch (e) {
      setNotice('Discover failed: ' + e.message);
    } finally {
      setLoading(false);
    }
  };

  const sendChat = async () => {
    if (!chatInput.trim()) return;
    const msg = chatInput;
    setChatInput('');
    setChat((c) => [...c, { role: 'user', content: msg }]);
    try {
      const res = await apiFetch('/api/chat', {
        method: 'POST',
        body: JSON.stringify({ message: msg }),
      });
      const data = await res.json();
      setChat((c) => [...c, { role: 'assistant', content: data.response || data.detail || 'No response' }]);
    } catch (e) {
      setChat((c) => [...c, { role: 'assistant', content: 'Error: ' + e.message }]);
    }
  };

  const logout = () => {
    document.cookie = 'session_token=; path=/; max-age=0';
    navigate('/');
  };

  const card = 'bg-gray-800/40 border border-gray-700/60 rounded-xl';

  return (
    <div className="min-h-screen bg-gray-950 text-gray-100">
      <header className="border-b border-gray-800">
        <div className="max-w-5xl mx-auto px-5 h-14 flex items-center justify-between">
          <span className="font-semibold tracking-tight">AmanAgent OS</span>
          <div className="flex items-center gap-4 text-sm">
            <span className="text-gray-400 hidden sm:inline">{user?.email}</span>
            <button onClick={logout} className="text-gray-400 hover:text-white">Logout</button>
          </div>
        </div>
      </header>

      <nav className="border-b border-gray-800">
        <div className="max-w-5xl mx-auto px-5 flex gap-1 overflow-x-auto">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`px-3 py-3 text-sm whitespace-nowrap border-b-2 transition-colors ${
                tab === t.id
                  ? 'border-blue-500 text-white'
                  : 'border-transparent text-gray-400 hover:text-gray-200'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </nav>

      <main className="max-w-5xl mx-auto px-5 py-8">
        {notice && (
          <div className="mb-6 text-sm text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-lg px-4 py-3">
            {notice}
          </div>
        )}

        {tab === 'overview' && (
          <div className="space-y-6">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              {[
                ['Total', jobs.length],
                ['Applied', jobs.filter((j) => j.status === 'applied').length],
                ['Pending', jobs.filter((j) => j.status === 'pending').length],
                ['Rejected', jobs.filter((j) => j.status === 'rejected').length],
              ].map(([label, value]) => (
                <div key={label} className={`${card} p-5`}>
                  <p className="text-xs uppercase tracking-wide text-gray-500">{label}</p>
                  <p className="text-2xl font-semibold mt-1">{value}</p>
                </div>
              ))}
            </div>
            <div className={`${card} p-5`}>
              <p className="text-sm text-gray-400 mb-3">Quick actions</p>
              <div className="flex flex-wrap gap-2">
                <button onClick={() => setTab('discover')} className="px-3 py-2 text-sm rounded-lg bg-blue-600 hover:bg-blue-500">Discover jobs</button>
                <button onClick={() => setTab('jobs')} className="px-3 py-2 text-sm rounded-lg bg-gray-700 hover:bg-gray-600">View jobs</button>
                <button onClick={() => setTab('chat')} className="px-3 py-2 text-sm rounded-lg bg-gray-700 hover:bg-gray-600">Ask agent</button>
              </div>
            </div>
          </div>
        )}

        {tab === 'jobs' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold">Applications</h2>
              <button onClick={loadJobs} className="text-sm text-blue-400 hover:underline">Refresh</button>
            </div>
            {jobs.length === 0 ? (
              <div className={`${card} p-10 text-center text-gray-500`}>No jobs yet. Try Discover.</div>
            ) : (
              <div className={`${card} divide-y divide-gray-800`}>
                {jobs.map((j) => (
                  <div key={j.id} className="p-4 flex items-center justify-between gap-4">
                    <div className="min-w-0">
                      <p className="font-medium truncate">{j.title}</p>
                      <p className="text-sm text-gray-500 truncate">{j.company} · {j.location}</p>
                    </div>
                    <span className="text-xs px-2 py-1 rounded-full bg-gray-700 text-gray-300 shrink-0">{j.status}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {tab === 'discover' && (
          <div className="space-y-6">
            <div className={`${card} p-5`}>
              <h2 className="text-lg font-semibold mb-3">Discover jobs</h2>
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  value={company}
                  onChange={(e) => setCompany(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && discover()}
                  placeholder="Company (e.g. Microsoft)"
                  className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
                />
                <button
                  onClick={discover}
                  disabled={loading}
                  className="px-4 py-2 text-sm rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50"
                >
                  {loading ? 'Searching…' : 'Search'}
                </button>
              </div>
            </div>
            {results.length > 0 && (
              <div className={`${card} divide-y divide-gray-800`}>
                {results.map((j) => (
                  <div key={j.id} className="p-4 flex items-center justify-between gap-4">
                    <div className="min-w-0">
                      <p className="font-medium truncate">{j.title}</p>
                      <p className="text-sm text-gray-500 truncate">{j.company} · {j.location}</p>
                    </div>
                    <button
                      onClick={() => { setTab('jobs'); }}
                      className="text-sm px-3 py-1.5 rounded-lg bg-gray-700 hover:bg-gray-600 shrink-0"
                    >
                      Apply
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {tab === 'chat' && (
          <div className={`${card} flex flex-col h-[560px]`}>
            <div className="flex-1 overflow-y-auto p-5 space-y-3">
              {chat.length === 0 && (
                <p className="text-center text-gray-500 text-sm py-10">Ask anything about your job search.</p>
              )}
              {chat.map((m, i) => (
                <div key={i} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  <div className={`max-w-[75%] px-3.5 py-2 rounded-2xl text-sm ${
                    m.role === 'user' ? 'bg-blue-600 text-white' : 'bg-gray-800 text-gray-100'
                  }`}>
                    {m.content}
                  </div>
                </div>
              ))}
            </div>
            <div className="border-t border-gray-800 p-3 flex gap-2">
              <input
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && sendChat()}
                placeholder="Message…"
                className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500"
              />
              <button onClick={sendChat} className="px-4 py-2 text-sm rounded-lg bg-blue-600 hover:bg-blue-500">Send</button>
            </div>
          </div>
        )}

        {tab === 'resume' && (
          <div className={`${card} p-5 space-y-3`}>
            <h2 className="text-lg font-semibold">Resume</h2>
            <textarea
              value={resume}
              onChange={(e) => setResume(e.target.value)}
              rows={14}
              placeholder='{"name": "Aman Pareek", "skills": ["Python", "React"]}'
              className="w-full bg-gray-900 border border-gray-700 rounded-lg p-3 text-sm font-mono focus:outline-none focus:border-blue-500"
            />
            <button
              onClick={async () => {
                try {
                  const res = await apiFetch('/api/resume', {
                    method: 'POST',
                    body: JSON.stringify({ resume: JSON.parse(resume) }),
                  });
                  const data = await res.json();
                  setNotice(data.message || 'Resume saved.');
                } catch (e) {
                  setNotice('Invalid JSON or save failed: ' + e.message);
                }
              }}
              className="px-4 py-2 text-sm rounded-lg bg-blue-600 hover:bg-blue-500"
            >
              Save
            </button>
          </div>
        )}

        {tab === 'video' && (
          <div className={`${card} p-5`}>
            <h2 className="text-lg font-semibold mb-2">Video interview prep</h2>
            <p className="text-sm text-gray-400">
              Practice recording is coming soon. For now, use the Chat tab to rehearse answers.
            </p>
          </div>
        )}

        {tab === 'social' && (
          <div className={`${card} p-5`}>
            <h2 className="text-lg font-semibold mb-2">Social imaging</h2>
            <p className="text-sm text-gray-400">
              Generate profile banners and post images from your resume — coming soon.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
