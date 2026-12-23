#!/bin/bash
# run_continuous.sh - Background job processing runner
# This script runs the job engine continuously in the background

cd /Users/amanpareek/Desktop/job-apply-agent

echo "🚀 Starting continuous job processing..."
echo "📋 Configuration: 50 jobs, auto-discover + submit"
echo "📝 Logs will be written to: job_log.txt"
echo ""

# Run in background with nohup (survives terminal close)
nohup ./job_engine.py autopilot --count 50 --discover --submit --no-restart-chrome > job_log.txt 2>&1 &

PID=$!
echo "✅ Process started with PID: $PID"
echo ""
echo "To check progress:"
echo "  tail -f job_log.txt"
echo ""
echo "To stop the process:"
echo "  kill $PID"