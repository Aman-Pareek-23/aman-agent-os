import React, { useState } from 'react';

const Dashboard = () => {
  const [jobId, setJobId] = useState('');

  const handleApply = async () => {
    // Call the new FastAPI backend
    await fetch('/api/apply', {
      method: 'POST',
      body: JSON.stringify({ job_id: jobId })
    });
  };

  return (
    <div className="p-4 md:p-8">
      <h1 className="text-2xl font-bold mb-4">AmanAgent OS</h1>
      <div className="flex flex-col md:flex-row gap-4">
        <input 
          className="border p-2 rounded"
          placeholder="Enter Job ID"
          value={jobId}
          onChange={(e) => setJobId(e.target.value)}
        />
        <button 
          className="bg-blue-600 text-white px-4 py-2 rounded"
          onClick={handleApply}
        >
          Auto-Apply
        </button>
      </div>
    </div>
  );
};

export default Dashboard;
