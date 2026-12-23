import React, { useState, useEffect, useRef } from 'react';
import { apiFetch } from '../api';

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'discover', label: 'Discover' },
  { id: 'chat', label: 'Chat' },
  { id: 'resume', label: 'Resume' },
  { id: 'video', label: 'Video' },
  { id: 'social', label: 'Social' },
];

export default function Dashboard({ user, onLogout }) {
  const [tab, setTab] = useState('chat'); // Default to chat like old site
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState('');

  // chat state
  const [chat, setChat] = useState([]);
  const [chatInput, setChatInput] = useState('');
  const [model, setModel] = useState('gemini'); // Model selector: gemini, claude, gpt4
  const [isThinking, setIsThinking] = useState(false);

  // discover state
  const [company, setCompany] = useState('');
  const [location, setLocation] = useState('');

  // resume state
  const [resume, setResume] = useState('');

  // chat ref for auto-scroll
  const chatRef = useRef(null);

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    if (chatRef.current) {
      chatRef.current.scrollTop = chatRef.current.scrollHeight;
    }
  }, [chat, isThinking]);

  useEffect(() => {
    loadJobs();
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
        body: JSON.stringify({ company: company.trim(), location: location.trim() }),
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

  const [results, setResults] = useState([]);

  const sendChat = async () => {
    if (!chatInput.trim()) return; // Allow queuing even when thinking
    
    const msg = chatInput;
    setChatInput('');

    // Add user message immediately
    setChat((c) => [...c, { role: 'user', content: msg }]);

    // If already thinking, queue the message (don't send yet)
    if (isThinking) {
      return;
    }

    setIsThinking(true);

    try {
      const res = await apiFetch('/api/chat', {
        method: 'POST',
        body: JSON.stringify({ message: msg, model }),
      });
      const data = await res.json();
      setChat((c) => [...c, { role: 'assistant', content: data.response || data.detail || 'No response' }]);
    } catch (e) {
      setChat((c) => [...c, { role: 'assistant', content: 'Error: ' + (e.message || 'Unknown error') }]);
    } finally {
      setIsThinking(false);
    }
  };

  const logout = () => {
    document.cookie = 'session_token=; path=/; max-age=0';
    window.location.href = '/';
  };

  const card = 'bg-white border border-gray-100 rounded-xl shadow-sm p-4';

  // Mobile menu state
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  return (
    <div className="min-h-screen bg-gray-50 text-gray-900 font-sans">
      {/* Header with mobile menu button */}
      <header className="bg-white border-b border-gray-100 sticky top-0 z-10">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <span className="font-bold text-lg tracking-tight">AmanAgent OS</span>
          <div className="flex items-center gap-2 text-sm font-medium hidden md:block">
            <span className="text-gray-500">{user?.email}</span>
            <button onClick={onLogout} className="text-gray-900 hover:text-blue-600">Logout</button>
          </div>
          {/* Mobile menu button */}
          <button
            onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            className="md:hidden text-gray-900 p-2"
            aria-label="Open menu"
          >
            ☰
          </button>
        </div>
      </header>

      {/* Mobile Menu */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 bg-black/50 z-20 flex items-center justify-center">
          <div className="bg-white rounded-lg p-6 w-full max-w-md space-y-4">
            <button
              onClick={() => setMobileMenuOpen(false)}
              className="absolute top-4 right-4 text-gray-500 hover:text-gray-900"
            >
              ✕
            </button>
            <nav className="space-y-3">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  onClick={() => {
                    setMobileMenuOpen(false);
                    setTab(t.id);
                  }}
                  className="w-full text-left py-2 px-3 rounded-lg text-sm hover:bg-gray-100"
                >
                  {t.label}
                </button>
              ))}
            </nav>
          </div>
        </div>
      )}

      <nav className="bg-white border-b border-gray-100">
        <div className="max-w-7xl mx-auto px-6 flex gap-2">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`flex-1 py-2 text-sm font-medium border-b-2 transition-colors ${
                tab === t.id
                  ? 'border-blue-600 text-blue-600'
                  : 'border-transparent text-gray-500 hover:text-gray-900'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </nav>

      <main className="max-w-7xl mx-auto px-6 py-4">
        {notice && (
          <div className="mb-4 text-sm text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded px-3 py-2">
            {notice}
          </div>
        )}

        {/* Overview Tab */}
        {tab === 'overview' && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
              {[
                ['Total', jobs.length],
                ['Applied', jobs.filter((j) => j.status === 'applied').length],
                ['Pending', jobs.filter((j) => j.status === 'pending').length],
                ['Rejected', jobs.filter((j) => j.status === 'rejected').length],
              ].map(([label, value]) => (
                <div key={label} className={`${card} flex flex-col items-center`}>
                  <p className="text-xs uppercase tracking-wide text-gray-400 mb-1">{label}</p>
                  <p className="text-2xl font-semibold">{value}</p>
                </div>
              ))}
            </div>
            <div className={card}>
              <p className="text-sm text-gray-400 mb-2">Quick actions</p>
              <div className="flex flex-col sm:flex-row gap-2">
                <button onClick={() => setTab('discover')} className="flex-1 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-center text-sm">
                  Discover jobs
                </button>
                <button onClick={() => setTab('jobs')} className="flex-1 py-2 rounded-lg bg-gray-700 hover:bg-gray-600 text-center text-sm">
                  View jobs
                </button>
                <button onClick={() => setTab('chat')} className="flex-1 py-2 rounded-lg bg-gray-700 hover:bg-gray-600 text-center text-sm">
                  Ask agent
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Jobs Tab */}
        {tab === 'jobs' && (
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold">Applications</h2>
              <button onClick={loadJobs} className="text-sm text-blue-400 hover:underline">Refresh</button>
            </div>
            {jobs.length === 0 ? (
              <div className="bg-white border border-gray-100 rounded-xl shadow-sm p-4 text-center py-8 text-gray-500">No jobs yet. Try <span className="text-blue-600">Discover</span>.</div>
            ) : (
              <div className="divide-y divide-gray-200">
                {jobs.map((j) => (
                  <div key={j.id} className="p-3 flex items-center justify-between gap-3">
                    <div>
                      <p className="font-medium truncate">{j.title}</p>
                      <p className="text-xs text-gray-500 truncate">{j.company} · {j.location}</p>
                    </div>
                    <span className="text-xs px-2 py-1 rounded-full bg-gray-200 text-gray-600 shrink-0">{j.status}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Discover Tab */}
        {tab === 'discover' && (
          <div className="space-y-4">
            <div className={`${card} p-5`}>
              <h2 className="text-lg font-semibold mb-3">Discover Jobs</h2>
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  value={company}
                  onChange={(e) => setCompany(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && discover()}
                  placeholder="Company (e.g. Microsoft)"
                  className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                />
                <input
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                  placeholder="Location (optional)"
                  className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                />
                <button
                  onClick={discover}
                  disabled={loading}
                  className="px-4 py-2 text-sm rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-medium disabled:opacity-50 transition-colors"
                >
                  {loading ? 'Searching…' : 'Search'}
                </button>
              </div>
            </div>
            {results.length > 0 && (
              <div className={`${card} divide-y divide-gray-200`}>
                {results.map((j) => (
                  <div key={j.id} className="p-4 flex items-center justify-between gap-3">
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-sm truncate">{j.title}</p>
                      <p className="text-xs text-gray-500 truncate mt-0.5">{j.company} · {j.location}</p>
                    </div>
                    <button
                      onClick={() => setTab('jobs')}
                      className="text-sm px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-medium shrink-0 transition-colors"
                    >
                      Apply
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Chat Tab - Fully Responsive & Usable */}
        {tab === 'chat' && (
          <div className={`${card} flex flex-col`} style={{ height: 'calc(100vh - 200px)', minHeight: '400px' }}>
            {/* Chat Area with auto-scroll */}
            <div
              ref={chatRef}
              className="flex-1 overflow-y-auto p-4 space-y-3"
              style={{ scrollBehavior: 'smooth' }}
            >
              {chat.length === 0 && (
                <div className="text-center text-gray-500 text-sm py-8">
                  <p className="mb-2">Ask anything about your job search.</p>
                  <p className="text-xs text-gray-400">Try: "Find Microsoft jobs in Noida" or "Apply to 3 backend roles"</p>
                </div>
              )}
              {chat.map((m, i) => (
                <div
                  key={i}
                  className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'} mb-3`}
                >
                  <div
                    className={`max-w-[85%] px-4 py-2.5 rounded-2xl text-sm leading-relaxed ${
                      m.role === 'user' 
                        ? 'bg-blue-600 text-white rounded-br-md' 
                        : 'bg-gray-100 text-gray-900 rounded-bl-md border border-gray-200'
                    }`}
                  >
                    {m.content}
                  </div>
                </div>
              ))}

              {/* Typing indicator when agent is thinking */}
              {isThinking && (
                <div className="flex items-start text-sm text-gray-500">
                  <div className="bg-gray-100 border border-gray-200 rounded-2xl px-4 py-3 self-start max-w-[85%] rounded-bl-md">
                    <div className="flex gap-1.5 items-center">
                      <span className="w-2 h-2 rounded-full bg-gray-400 animate-bounce" style={{ animationDelay: '0ms' }} />
                      <span className="w-2 h-2 rounded-full bg-gray-400 animate-bounce" style={{ animationDelay: '150ms' }} />
                      <span className="w-2 h-2 rounded-full bg-gray-400 animate-bounce" style={{ animationDelay: '300ms' }} />
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Input Area - ALWAYS visible, never blocks the chat */}
            <div className="border-t border-gray-200 p-3 bg-white">
              <div className="flex gap-2 items-end">
                {/* Model Selector - Same models as old site (Ollama) */}
                <select
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  className="px-3 py-2 text-sm border border-gray-300 rounded-lg bg-white focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                  aria-label="Select AI model"
                >
                  <option value="qwen3.8:27b-mlx">Qwen3.8 27B (Fast)</option>
                  <option value="gemma4:12b-mlx">Gemma4 12B</option>
                  <option value="qwen3:14b-32k">Qwen3 14B</option>
                  <option value="qwen3.5:9b-32k">Qwen3.5 9B</option>
                </select>
                
                {/* Message Input */}
                <input
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      sendChat();
                    }
                  }}
                  placeholder="Message… (queue multiple messages)"
                  className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                  aria-label="Chat input"
                />
                
                {/* Send Button */}
                <button
                  onClick={sendChat}
                  className="px-4 py-2 text-sm rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-medium transition-colors"
                  aria-label="Send message"
                >
                  Send
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Resume Tab */}
        {tab === 'resume' && (
          <div className={`${card} p-5 space-y-3`}>
            <h2 className="text-lg font-semibold">Resume</h2>
            <textarea
              value={resume}
              onChange={(e) => setResume(e.target.value)}
              placeholder="Your resume content or summary..."
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 h-32 p-3"
            ></textarea>
          </div>
        )}

        {/* Video Tab */}
        {tab === 'video' && (
          <div className={`${card} p-5 text-center text-gray-500`}>
            <h2 className="text-lg font-semibold mb-4">Video</h2>
            <p>Video features coming soon!</p>
          </div>
        )}

        {/* Social Tab */}
        {tab === 'social' && (
          <div className={`${card} p-5 text-center text-gray-500`}>
            <h2 className="text-lg font-semibold mb-4">Social</h2>
            <p>Social features coming soon!</p>
          </div>
        )}
      </main>
    </div>
  );
}