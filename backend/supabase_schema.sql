CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email TEXT UNIQUE NOT NULL,
    role TEXT DEFAULT 'user',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE resumes (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT NOT NULL,
    country TEXT,
    posted_at TIMESTAMPTZ,
    ats_vendor TEXT,
    score REAL DEFAULT 0.0,
    matched_skills TEXT,
    exp_signal TEXT,
    liveness TEXT DEFAULT 'unchecked',
    status TEXT DEFAULT 'new',
    notes TEXT DEFAULT '',
    description TEXT,
    discovered_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE blocked_companies (
    company_lower TEXT PRIMARY KEY,
    reason TEXT DEFAULT '',
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Seed current employer Amazon as blocked by default
INSERT OR IGNORE INTO blocked_companies (company_lower, reason, added_at) VALUES ('amazon', 'Current employer', NOW());