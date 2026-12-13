"""Regenerates data/demo_jobs.csv: 40 SYNTHETIC postings. Not real vacancies, not real hiring trends.

Run from the project root:  python scripts/generate_demo_data.py
The output is deterministic (fixed seed) so the committed CSV is reproducible.
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(2026)
LABEL = "SYNTHETIC DEMONSTRATION DATA - not a real vacancy"

COMPANIES = ["Lumen Ridge Analytics", "Kestrel Data Labs", "BlueFern Systems", "Orchid Cloudworks", "Quillstone Retail Tech",
             "Harborlight Finance Tech", "Mosaic Health Informatics", "Tidewater Logistics Software", "Pinecrest Insights",
             "Vantage Loop Labs", "Copperleaf Commerce", "Northgate Mobility", "Sable & Finch Consulting", "Aurora Grid Energy",
             "Redwood Learning Systems", "Zephyr Media Metrics", "Granite Peak Software", "Ember Fintech Works",
             "Willow Bay Analytics", "Cobalt Harvest AgriTech"]
LOCATIONS = ["Pune, India", "Mumbai, India", "Bengaluru, India", "Hyderabad, India", "Chennai, India", "Delhi NCR, India",
             "Remote (India)", "Remote (Global)", "London, UK", "Berlin, Germany", "Toronto, Canada", "Singapore"]
SALARY = {"India": ["INR 4-7 LPA", "INR 6-10 LPA", "INR 9-15 LPA", "INR 14-22 LPA", "INR 22-35 LPA"],
          "Other": ["USD 55,000 - 75,000", "USD 80,000 - 110,000", "GBP 45,000 - 60,000", "EUR 55,000 - 75,000", "SGD 70,000 - 95,000"]}
LEVEL_YEARS = {"Entry Level": "0-2 years", "Mid Level": "3-5 years", "Senior": "6+ years", "Lead / Principal": "9+ years"}
INTRO = ["Join a small team that turns messy operational data into decisions.", "We are growing our data function and need someone hands-on.",
         "You will work closely with product and engineering to ship work that is used every week.",
         "This role sits between business stakeholders and the technology team.", "We value clear thinking and well-documented work."]

ROLES = {
    "Data Analyst": dict(titles=["Data Analyst", "Junior Data Analyst", "Senior Data Analyst", "Marketing Data Analyst"],
        core=["SQL", "Excel", "Python"], extra=["Pandas", "Tableau", "Power BI", "Statistics", "Data Visualization", "A/B testing", "MySQL"],
        duties=["Write SQL queries to answer business questions", "Build weekly KPI reports and dashboards", "Clean and validate data before analysis",
                "Present findings to non-technical stakeholders"], levels=["Entry Level", "Entry Level", "Mid Level", "Senior"]),
    "BI Analyst": dict(titles=["BI Analyst", "Power BI Developer", "Business Intelligence Analyst", "Reporting Analyst"],
        core=["SQL", "Power BI"], extra=["Tableau", "Excel", "Data Warehousing", "ETL", "Azure", "SQL Server", "DAX"],
        duties=["Design interactive dashboards", "Model data for self-service reporting", "Automate recurring reports", "Document metric definitions"],
        levels=["Mid Level", "Mid Level", "Senior", "Entry Level"]),
    "Data Scientist": dict(titles=["Data Scientist", "Junior Data Scientist", "Senior Data Scientist", "Applied Data Scientist", "Data Scientist - Forecasting", "Lead Data Scientist"],
        core=["Python", "Machine Learning", "SQL"], extra=["Scikit-learn", "Pandas", "NumPy", "Regression", "Classification", "Statistics", "Deep Learning", "Time series", "Feature engineering", "Git"],
        duties=["Develop and evaluate predictive models", "Run experiments and interpret results", "Translate model output into recommendations", "Work with engineers to deploy models"],
        levels=["Mid Level", "Entry Level", "Senior", "Mid Level", "Mid Level", "Lead / Principal"]),
    "Machine Learning Engineer": dict(titles=["Machine Learning Engineer", "ML Engineer", "Senior Machine Learning Engineer", "MLOps Engineer"],
        core=["Python", "Machine Learning", "Docker"], extra=["PyTorch", "TensorFlow", "AWS", "Kubernetes", "CI/CD", "Scikit-learn", "Deep Learning", "Git", "Airflow"],
        duties=["Productionise models as services", "Build training and evaluation pipelines", "Monitor model performance in production", "Optimise inference cost and latency"],
        levels=["Mid Level", "Mid Level", "Senior", "Mid Level"]),
    "NLP / GenAI Engineer": dict(titles=["NLP Engineer", "Generative AI Engineer", "LLM Application Developer"],
        core=["Python", "NLP"], extra=["Transformers", "LLM", "Generative AI", "RAG", "LangChain", "Hugging Face", "PyTorch", "Vector database", "Prompt engineering", "FastAPI"],
        duties=["Build text-processing and retrieval features", "Evaluate model outputs with agreed test sets", "Integrate language models into internal tools", "Document limitations and failure cases"],
        levels=["Mid Level", "Senior", "Entry Level"]),
    "Backend Developer": dict(titles=["Python Backend Developer", "Backend Developer", "Flask Developer", "Senior Backend Engineer", "Django Developer", "Java Backend Developer"],
        core=["Python", "REST API", "SQL"], extra=["Flask", "Django", "FastAPI", "PostgreSQL", "MySQL", "Docker", "Git", "Redis", "AWS", "Pytest", "SQLAlchemy"],
        duties=["Design and build REST APIs", "Write tested, maintainable server-side code", "Model relational data and write migrations", "Review code and improve reliability"],
        levels=["Entry Level", "Mid Level", "Mid Level", "Senior", "Mid Level", "Mid Level"]),
    "Full Stack Developer": dict(titles=["Full Stack Developer", "Full Stack Python Developer", "Senior Full Stack Engineer"],
        core=["JavaScript", "HTML", "CSS"], extra=["Python", "Flask", "React", "Node.js", "PostgreSQL", "REST API", "Git", "Docker", "TypeScript"],
        duties=["Build features end to end, from database to interface", "Turn designs into responsive pages", "Write integration tests for key flows"],
        levels=["Mid Level", "Entry Level", "Senior"]),
    "Data Engineer": dict(titles=["Data Engineer", "Junior Data Engineer", "Senior Data Engineer", "Analytics Engineer"],
        core=["SQL", "Python", "ETL"], extra=["Apache Spark", "Airflow", "AWS", "Azure", "Snowflake", "Kafka", "PostgreSQL", "Docker", "Git", "Data Warehousing"],
        duties=["Build and monitor batch data pipelines", "Model warehouse tables for analysts", "Improve data quality checks", "Control pipeline cost and run time"],
        levels=["Mid Level", "Entry Level", "Senior", "Mid Level"]),
    "DevOps / Cloud Engineer": dict(titles=["DevOps Engineer", "Cloud Engineer", "Platform Engineer"],
        core=["Linux", "Docker", "CI/CD"], extra=["AWS", "Azure", "Kubernetes", "Terraform", "Git", "GitHub", "Python", "Bash"],
        duties=["Maintain deployment pipelines", "Automate infrastructure with code", "Improve monitoring and alerting"],
        levels=["Mid Level", "Senior", "Mid Level"]),
}
COUNTS = {"Data Analyst": 6, "BI Analyst": 4, "Data Scientist": 6, "Machine Learning Engineer": 4, "NLP / GenAI Engineer": 3,
          "Backend Developer": 6, "Full Stack Developer": 3, "Data Engineer": 5, "DevOps / Cloud Engineer": 3}
assert sum(COUNTS.values()) == 40

# Natural-language variants so the extractor is exercised on aliases, not just exact names.
VARIANTS = {"AWS": ["AWS", "Amazon Web Services"], "Scikit-learn": ["scikit-learn", "sklearn"], "REST API": ["REST APIs", "RESTful services"],
            "Machine Learning": ["machine learning", "ML"], "Power BI": ["Power BI", "PowerBI"], "PostgreSQL": ["PostgreSQL", "Postgres"],
            "Kafka": ["Kafka", "Apache Kafka"], "RAG": ["RAG", "retrieval-augmented generation"], "NLP": ["NLP", "natural language processing"],
            "LLM": ["LLMs", "large language models"], "Statistics": ["statistics", "statistical analysis"],
            "Vector database": ["vector databases", "vector stores"], "Time series": ["time series", "time-series analysis"],
            "Feature engineering": ["feature engineering"], "CI/CD": ["CI/CD", "continuous integration"], "Git": ["Git", "version control"]}


def phrase(skill):
    return random.choice(VARIANTS.get(skill, [skill]))


def build_rows():
    rows, n = [], 0
    for role, count in COUNTS.items():
        spec = ROLES[role]
        for i in range(count):
            n += 1
            title = spec["titles"][i % len(spec["titles"])]
            level = spec["levels"][i % len(spec["levels"])]
            if "Junior" in title:
                level = "Entry Level"
            if "Senior" in title:
                level = "Senior"
            if "Lead" in title:
                level = "Lead / Principal"
            company, location = COMPANIES[(n * 7) % len(COMPANIES)], LOCATIONS[(n * 5 + i) % len(LOCATIONS)]
            needed = spec["core"] + random.sample(spec["extra"], k=random.randint(2, 4))
            nice = random.sample([e for e in spec["extra"] if e not in needed], k=min(2, len(spec["extra"]) - 3)) or []
            duties = random.sample(spec["duties"], k=3)
            posted = date(2026, 6, 1) + timedelta(days=random.randint(0, 180))
            india = "India" in location or "Remote (India)" in location
            band = {"Entry Level": (0, 1), "Mid Level": (1, 3), "Senior": (3, 4), "Lead / Principal": (4, 4)}[level]
            salary = SALARY["India" if india else "Other"][random.randint(*band)] if n % 5 else ""
            listed = ", ".join(needed) if n % 2 == 0 else ""
            desc = (f"[SYNTHETIC DEMO POSTING] {random.choice(INTRO)}\n\nResponsibilities:\n- " + "\n- ".join(duties)
                    + f"\n\nRequirements: {LEVEL_YEARS[level]} of experience. Hands-on knowledge of "
                    + ", ".join(phrase(s) for s in needed[:-1]) + f" and {phrase(needed[-1])}."
                    + (f" Nice to have: {', '.join(phrase(s) for s in nice)}." if nice else "")
                    + "\n\nThis posting is fictional and was generated for demonstrating CareerPulse.")
            if n == 3:
                desc += "\nNote: we use Java services elsewhere, but this team does not use JavaScript frameworks."
            if n == 11:
                desc += "\nOur R&D group sits next door, and we love a good team lunch."
            rows.append({
                "job_title": title, "company": company, "location": location, "job_description": desc,
                "required_skills": listed, "experience_level": level,
                "employment_type": random.choice(["Full-time"] * 6 + ["Contract"]), "salary_range": salary,
                "posting_date": posted.isoformat(), "source_url": f"https://example.com/synthetic-demo/job-{n:03d}",
                "data_label": LABEL,
            })
    return rows


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent / "data"
    rows = build_rows()
    fields = list(rows[0].keys())
    with open(root / "demo_jobs.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with open(root / "jobs_template.csv", "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow(fields[:-1])
    print(f"Wrote {len(rows)} synthetic rows.")
