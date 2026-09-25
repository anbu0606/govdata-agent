"""Seed data generator for GovData-Agent Australian Municipal Dataset.

Generates realistic, production-grade municipal expenditure, incident management,
and contractor procurement records with deliberate analytical edge cases.
"""

import sqlite3
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).resolve().parent / "govdata.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

def init_db(db_path: Path = DB_PATH, schema_path: Path = SCHEMA_PATH) -> sqlite3.Connection:
    """Initialize database from schema.sql."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON;")
    with open(schema_path, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    return conn

def populate_seed_data(conn: sqlite3.Connection, seed: int = 42) -> dict:
    """Populate database with deterministic municipal records and edge cases."""
    random.seed(seed)
    cursor = conn.cursor()

    # 1. Departments
    departments = [
        ("DEP-ENG", "Infrastructure & Civil Engineering", "City Works", "Marcus Sterling", "BGT-ENG-01"),
        ("DEP-ENV", "Parks, Recreation & Urban Forestry", "Environment & Community", "Dr. Elena Vance", "BGT-ENV-02"),
        ("DEP-WST", "Resource Recovery & Waste Logistics", "City Operations", "David O'Connor", "BGT-WST-03"),
        ("DEP-TRA", "Transport, Traffic & Active Mobility", "City Works", "Sarah Jenkins", "BGT-TRA-04"),
        ("DEP-DRN", "Stormwater & Flood Resilience", "City Operations", "Amit Patel", "BGT-DRN-05"),
        ("DEP-COR", "Corporate Governance & Digital Services", "Corporate Services", "Claire Thornton", "BGT-COR-06"),
    ]

    cursor.executemany(
        """INSERT INTO departments (dept_id, name, division, head_of_department, budget_code, created_at)
           VALUES (?, ?, ?, ?, ?, datetime('now', '-3 years'))""",
        departments
    )

    # 2. Budget Allocations (2024, 2025, 2026 across Q1-Q4)
    budget_allocations = []
    allocation_idx = 1
    
    dept_base_budgets = {
        "DEP-ENG": 2_400_000.0,
        "DEP-ENV": 1_250_000.0,
        "DEP-WST": 1_850_000.0,
        "DEP-TRA": 1_600_000.0,
        "DEP-DRN": 1_450_000.0,
        "DEP-COR": 850_000.0,
    }

    years = [2024, 2025, 2026]
    quarters = ["Q1", "Q2", "Q3", "Q4"]

    for year in years:
        for quarter in quarters:
            # Skip future quarters for 2026 (analytical realism)
            if year == 2026 and quarter in ["Q3", "Q4"]:
                continue
                
            for dept_id, base_bgt in dept_base_budgets.items():
                alloc_id = f"ALC-{allocation_idx:04d}"
                allocation_idx += 1
                
                # Quarterly allocated budget with minor inflation
                year_multiplier = 1.0 + (year - 2024) * 0.045
                allocated = round(base_bgt * year_multiplier * random.uniform(0.92, 1.08), 2)
                
                # Introduce specific scenarios:
                # Q3 2025: Major winter storm caused heavy overspend in Drainage and Engineering
                if year == 2025 and quarter == "Q3" and dept_id in ["DEP-DRN", "DEP-ENG"]:
                    spent = round(allocated * random.uniform(1.25, 1.45), 2) # severe overspend
                # DEP-COR consistently runs slight underspend (efficiency)
                elif dept_id == "DEP-COR":
                    spent = round(allocated * random.uniform(0.85, 0.94), 2)
                else:
                    spent = round(allocated * random.uniform(0.88, 1.12), 2)
                    
                variance = round(allocated - spent, 2)
                
                status = "Approved"
                if abs(variance) > (allocated * 0.25):
                    status = "Revised"
                elif year == 2026 and quarter == "Q2":
                    status = "Pending Review"

                budget_allocations.append((alloc_id, dept_id, year, quarter, allocated, spent, variance, status))

    cursor.executemany(
        """INSERT INTO budget_allocations 
           (allocation_id, dept_id, fiscal_year, quarter, budget_allocated, actual_spent, variance, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        budget_allocations
    )

    # 3. Service Incidents
    categories_by_dept = {
        "DEP-ENG": ["Roads & Footpaths", "Bridge & Tunnel Maintenance", "Street Lighting"],
        "DEP-ENV": ["Parks & Gardens", "Urban Tree Management", "Playground Safety"],
        "DEP-WST": ["Waste Collection & Disposal", "Illegal Dumping", "Recycling Processing"],
        "DEP-TRA": ["Traffic Signal Faults", "Pedestrian Crossing Upgrades", "Bicycle Lane Maintenance"],
        "DEP-DRN": ["Stormwater & Drainage", "Flash Flood Mitigation", "Culvert Blockage"],
    } # DEP-COR has 0 incidents intentionally!

    suburbs = [
        "Melbourne CBD", "Carlton", "Richmond", "Southbank", "Docklands",
        "South Yarra", "Fitzroy", "St Kilda", "Parkville", "North Melbourne"
    ]
    severities = ["Low", "Medium", "High", "Critical"]
    severity_weights = [0.45, 0.35, 0.15, 0.05]

    service_incidents = []
    incident_idx = 1
    start_date = datetime(2024, 1, 15)

    # Generate 140 realistic incidents
    for _ in range(140):
        inc_id = f"INC-{incident_idx:05d}"
        incident_idx += 1

        dept_id = random.choice(list(categories_by_dept.keys()))
        category = random.choice(categories_by_dept[dept_id])
        suburb = random.choice(suburbs)
        severity = random.choices(severities, weights=severity_weights)[0]

        # Date between Jan 2024 and mid 2026
        day_offset = random.randint(0, 850)
        report_dt = start_date + timedelta(days=day_offset)
        reported_date_str = report_dt.strftime("%Y-%m-%d")

        # Determine status and resolution days
        # Recent incidents (within last 30 days of dataset) more likely Open/In Progress
        if day_offset > 820:
            status = random.choice(["Open", "In Progress", "Escalated"])
            resolution_days: Optional[int] = None
        else:
            status = random.choices(["Resolved", "Closed", "In Progress", "Open"], weights=[0.60, 0.25, 0.10, 0.05])[0]
            if status in ["Resolved", "Closed"]:
                if severity == "Critical":
                    resolution_days = random.randint(1, 5)
                elif severity == "High":
                    resolution_days = random.randint(3, 14)
                elif severity == "Medium":
                    resolution_days = random.randint(7, 30)
                else:
                    resolution_days = random.randint(10, 60)
            else:
                resolution_days = None # Intentional NULL for active incidents

        # Cost estimate based on severity and category
        base_cost = {
            "Critical": random.uniform(8000.0, 35000.0),
            "High": random.uniform(3000.0, 12000.0),
            "Medium": random.uniform(800.0, 4000.0),
            "Low": random.uniform(200.0, 1200.0)
        }[severity]
        estimated_cost = round(base_cost, 2)

        service_incidents.append((
            inc_id, dept_id, category, suburb, severity, reported_date_str, resolution_days, status, estimated_cost
        ))

    cursor.executemany(
        """INSERT INTO service_incidents 
           (incident_id, dept_id, category, suburb, severity, reported_date, resolution_days, status, estimated_cost)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        service_incidents
    )

    # 4. Contractor Work Orders
    contractors_by_dept = {
        "DEP-ENG": ["CivicRoads Victoria", "UrbanSpark Electrical Systems"],
        "DEP-ENV": ["GreenThumb Horticultural Services", "CityPark Arborists"],
        "DEP-WST": ["CleanCity Waste Logistics", "EcoRecycle Transport"],
        "DEP-TRA": ["MetroTraffic Engineering", "SignalTech Solutions"],
        "DEP-DRN": ["Apex Drainage & Civil", "AquaFlow Hydro Jetting"],
    }

    hourly_rates = {
        "CivicRoads Victoria": 145.0,
        "UrbanSpark Electrical Systems": 160.0,
        "GreenThumb Horticultural Services": 85.0,
        "CityPark Arborists": 110.0,
        "CleanCity Waste Logistics": 125.0,
        "EcoRecycle Transport": 95.0,
        "MetroTraffic Engineering": 175.0,
        "SignalTech Solutions": 185.0,
        "Apex Drainage & Civil": 155.0,
        "AquaFlow Hydro Jetting": 165.0,
    }

    contractor_work_orders = []
    order_idx = 1

    # Attach work orders to resolved, closed, or high/critical in-progress incidents
    for inc in service_incidents:
        inc_id = inc[0]
        dept_id = inc[1]
        severity = inc[4]
        rep_date = datetime.strptime(inc[5], "%Y-%m-%d")
        inc_status = inc[7]

        # 70% of incidents trigger a contractor work order
        if random.random() < 0.70:
            order_id = f"CWO-{order_idx:05d}"
            order_idx += 1

            avail_contractors = contractors_by_dept.get(dept_id, ["General Municipal Maintenance"])
            contractor = random.choice(avail_contractors)
            rate = hourly_rates.get(contractor, 120.0)

            if severity in ["Critical", "High"]:
                hours = round(random.uniform(24.0, 110.0), 1)
            else:
                hours = round(random.uniform(4.0, 36.0), 1)

            total_cost = round(hours * rate, 2)

            if inc_status in ["Resolved", "Closed"]:
                comp_dt = rep_date + timedelta(days=random.randint(1, 20))
                completion_date_str = comp_dt.strftime("%Y-%m-%d")
                quality_score = random.choices([3, 4, 5, 2, 1], weights=[0.25, 0.50, 0.20, 0.04, 0.01])[0]
            else:
                completion_date_str = None
                quality_score = None # Work in progress

            contractor_work_orders.append((
                order_id, inc_id, contractor, hours, rate, total_cost, completion_date_str, quality_score
            ))

    cursor.executemany(
        """INSERT INTO contractor_work_orders 
           (work_order_id, incident_id, contractor_name, hours_billed, hourly_rate, total_cost, completion_date, quality_score)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        contractor_work_orders
    )

    conn.commit()

    summary = {
        "departments": len(departments),
        "budget_allocations": len(budget_allocations),
        "service_incidents": len(service_incidents),
        "contractor_work_orders": len(contractor_work_orders),
    }
    return summary

def seed_database(db_path: Path = DB_PATH) -> dict:
    """Entrypoint to initialize and populate the database."""
    conn = init_db(db_path=db_path)
    try:
        summary = populate_seed_data(conn)
        return summary
    finally:
        conn.close()

if __name__ == "__main__":
    print(f"Initializing database at: {DB_PATH}")
    stats = seed_database()
    print("Seed data successfully populated!")
    for table, count in stats.items():
        print(f"  • {table}: {count} records")
