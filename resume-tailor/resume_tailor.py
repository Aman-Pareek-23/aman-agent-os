#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Deterministic ATS Keyword Gap Analyzer & RenderCV Typst PDF Tailor.

Never fabricates experience or skills:
  - Compares a job description from job-apply-agent/data/jobs.db against Aman's verified skill bank
  - Reports exact matched skills, missing JD skills, and ATS overlap percentage
  - Reorders verified skills in master_resume.yaml so JD-relevant skills appear first, then renders a crisp ATS-safe PDF via RenderCV (Typst)
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
MASTER_YAML = HERE / "master_resume.yaml"
OUT_DIR = HERE / "tailored"
JOBS_DB = Path("/Users/amanpareek/Desktop/job-apply-agent/data/jobs.db")
RENDERCV_BIN = Path("/Users/amanpareek/Desktop/local-agent/.venv/bin/rendercv")

VERIFIED_SKILLS = [
    "Java", "C++", "Python", "C", "JavaScript", "Rust", "C#", "Kotlin",
    "Spring Boot", ".NET", "React.js", "Node.js", "Dropwizard",
    "AWS", "Lambda", "API Gateway", "DynamoDB", "CDK", "AppConfig", "CloudWatch", "SNS", "SQS",
    "Kafka", "Apache Kafka", "MySQL", "PostgreSQL", "Postgres", "Snowflake", "Redis",
    "Docker", "Git", "Jenkins", "JUnit", "CodeBuild", "CodePipeline", "CI/CD", "Linux",
    "Microservices", "Distributed Systems", "System Design", "REST API", "WebSockets",
    "LLM", "AI Agents", "MCP", "NLP",
]

COMMON_JD_TECH = [
    *VERIFIED_SKILLS,
    "Go", "Golang", "Kubernetes", "K8s", "Terraform", "GCP", "Azure", "GraphQL", "gRPC",
    "MongoDB", "Elasticsearch", "Cassandra", "RabbitMQ", "Spark", "Airflow", "Scala", "TypeScript",
]


def load_job(job_id: int) -> dict[str, Any]:
    conn = sqlite3.connect(f"file:{JOBS_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    if not row:
        raise SystemExit(f"Job ID {job_id} not found in {JOBS_DB}")
    return dict(row)


def analyze_jd(jd_text: str) -> dict[str, Any]:
    clean = re.sub(r"<[^>]+>", " ", html.unescape(jd_text or ""))
    low = clean.lower()

    def _has(term: str) -> bool:
        return re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", low) is not None

    verified_lower = {s.lower() for s in VERIFIED_SKILLS}
    jd_found = []
    for term in COMMON_JD_TECH:
        if _has(term) and term.lower() not in {t.lower() for t in jd_found}:
            jd_found.append(term)

    matched = [t for t in jd_found if t.lower() in verified_lower]
    missing = [t for t in jd_found if t.lower() not in verified_lower]
    pct = round(100.0 * len(matched) / max(len(jd_found), 1), 1)
    return {
        "ats_overlap_pct": pct,
        "matched_verified_skills": matched,
        "missing_from_resume": missing,
    }


def render_tailored_pdf(job_id: int | None = None) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc = yaml.safe_load(MASTER_YAML.read_text(encoding="utf-8"))
    analysis = None
    tag = "base"

    if job_id is not None:
        job = load_job(job_id)
        analysis = analyze_jd(f"{job['title']}\n{job['description']}")
        matched_set = {s.lower() for s in analysis["matched_verified_skills"]}
        # Truthfully reorder comma-separated skills so matched verified skills appear first
        for entry in doc["cv"]["sections"].get("skills", []):
            items = [x.strip() for x in entry["details"].split(",") if x.strip()]
            items.sort(key=lambda x: (0 if any(m in x.lower() for m in matched_set) else 1))
            entry["details"] = ", ".join(items)
        slug = re.sub(r"[^a-z0-9]+", "_", f"{job['company']}_{job_id}".lower()).strip("_")[:40]
        tag = slug

    yaml_out = OUT_DIR / f"aman_pareek_{tag}.yaml"
    yaml_out.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")

    out_folder = OUT_DIR / f"build_{tag}"
    res = subprocess.run(
        [str(RENDERCV_BIN), "render", str(yaml_out), "--output-folder", str(out_folder)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if res.returncode != 0:
        raise RuntimeError(f"rendercv failed: {res.stderr or res.stdout}")

    pdfs = list(out_folder.glob("*.pdf"))
    pdf_path = pdfs[0] if pdfs else None
    return {
        "tag": tag,
        "yaml": str(yaml_out),
        "pdf": str(pdf_path) if pdf_path else "",
        "pdf_exists": bool(pdf_path and pdf_path.is_file()),
        "analysis": analysis,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic ATS Keyword Analyzer & RenderCV Resume Tailor")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_an = sub.add_parser("analyze", help="Analyze ATS keyword match for a job ID in jobs.db")
    p_an.add_argument("job_id", type=int)
    p_an.set_defaults(
        func=lambda a: print(
            json.dumps(
                {
                    "job_id": a.job_id,
                    "company": (j := load_job(a.job_id))["company"],
                    "title": j["title"],
                    **analyze_jd(f"{j['title']}\n{j['description']}"),
                },
                indent=2,
            )
        )
    )

    p_ren = sub.add_parser("render", help="Render ATS-safe Typst PDF via RenderCV (optionally tailored to a job ID)")
    p_ren.add_argument("--job-id", type=int, default=None)
    p_ren.set_defaults(func=lambda a: print(json.dumps(render_tailored_pdf(a.job_id), indent=2)))

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
