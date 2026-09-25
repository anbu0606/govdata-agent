-- GovData-Agent Enterprise Relational Schema
-- Australian Municipal Financial & Operational Open Data Architecture

PRAGMA foreign_keys = ON;

-- 1. Departments & Operational Divisions
DROP TABLE IF EXISTS contractor_work_orders;
DROP TABLE IF EXISTS service_incidents;
DROP TABLE IF EXISTS budget_allocations;
DROP TABLE IF EXISTS departments;

CREATE TABLE departments (
    dept_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    division TEXT NOT NULL,
    head_of_department TEXT NOT NULL,
    budget_code TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP)
);

-- 2. Budget Allocations & Quarterly Expenditure
CREATE TABLE budget_allocations (
    allocation_id TEXT PRIMARY KEY,
    dept_id TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL,
    quarter TEXT NOT NULL CHECK (quarter IN ('Q1', 'Q2', 'Q3', 'Q4')),
    budget_allocated REAL NOT NULL,
    actual_spent REAL NOT NULL,
    variance REAL NOT NULL, -- budget_allocated - actual_spent (positive = underspend, negative = overspend)
    status TEXT NOT NULL CHECK (status IN ('Approved', 'Pending Review', 'Revised')),
    FOREIGN KEY (dept_id) REFERENCES departments(dept_id) ON DELETE RESTRICT
);

-- 3. Public Service Incidents & Maintenance Requests
CREATE TABLE service_incidents (
    incident_id TEXT PRIMARY KEY,
    dept_id TEXT NOT NULL,
    category TEXT NOT NULL,
    suburb TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('Low', 'Medium', 'High', 'Critical')),
    reported_date TEXT NOT NULL,
    resolution_days INTEGER, -- NULL indicates currently unresolved / open
    status TEXT NOT NULL CHECK (status IN ('Open', 'In Progress', 'Resolved', 'Closed', 'Escalated')),
    estimated_cost REAL NOT NULL,
    FOREIGN KEY (dept_id) REFERENCES departments(dept_id) ON DELETE RESTRICT
);

-- 4. Contractor Work Orders & Billing
CREATE TABLE contractor_work_orders (
    work_order_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    contractor_name TEXT NOT NULL,
    hours_billed REAL NOT NULL,
    hourly_rate REAL NOT NULL,
    total_cost REAL NOT NULL,
    completion_date TEXT, -- NULL indicates in-progress
    quality_score INTEGER CHECK (quality_score IS NULL OR (quality_score >= 1 AND quality_score <= 5)),
    FOREIGN KEY (incident_id) REFERENCES service_incidents(incident_id) ON DELETE CASCADE
);

-- Optimized Performance Indexes for Analytical Filtering & Joins
CREATE INDEX idx_budget_dept_year ON budget_allocations(dept_id, fiscal_year);
CREATE INDEX idx_budget_quarter ON budget_allocations(fiscal_year, quarter);
CREATE INDEX idx_incidents_dept_cat ON service_incidents(dept_id, category);
CREATE INDEX idx_incidents_suburb_status ON service_incidents(suburb, status);
CREATE INDEX idx_incidents_reported_date ON service_incidents(reported_date);
CREATE INDEX idx_work_orders_incident ON contractor_work_orders(incident_id);
CREATE INDEX idx_work_orders_contractor ON contractor_work_orders(contractor_name);
