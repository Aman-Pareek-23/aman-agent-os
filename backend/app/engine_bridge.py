import os
import subprocess

def run_job_apply(job_id: int):
    # This bridges the API to your existing engine
    cmd = f"/Users/amanpareek/Desktop/job-apply-agent/job_engine.py auto-apply --job-id {job_id} --submit --no-restart-chrome"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return result.stdout

# Example usage for the API
if __name__ == "__main__":
    print(run_job_apply(375))
