"""Skill canonicalisation and counting.

The model reports skills as they are written in each posting ("Postgres",
"PostgreSQL", "postgresql 14"). Counting is done here, once per posting, against
a canonical name plus its alias list - the same shape commercial taxonomies use
(one official name per skill, aliases and acronyms recognised).
"""
from __future__ import annotations

import re
from collections import Counter

SKILL_ALIASES: dict[str, list[str]] = {
    "Python": ["python", "python3", "py"],
    "SQL": ["sql", "t-sql", "tsql", "ansi sql"],
    "PostgreSQL": ["postgres", "postgresql", "psql", "postgre"],
    "MySQL": ["mysql", "mariadb"],
    "Snowflake": ["snowflake"],
    "BigQuery": ["bigquery", "big query"],
    "Redshift": ["redshift"],
    "Databricks": ["databricks"],
    "dbt": ["dbt"],
    "Airflow": ["airflow", "apache airflow"],
    "Spark": ["spark", "pyspark", "apache spark"],
    "Kafka": ["kafka", "apache kafka"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "Excel": ["excel", "ms excel", "microsoft excel", "spreadsheets", "google sheets"],
    "Power BI": ["power bi", "powerbi", "power-bi"],
    "Tableau": ["tableau"],
    "Looker": ["looker", "looker studio"],
    "JavaScript": ["javascript", "js", "java script", "es6"],
    "TypeScript": ["typescript", "ts"],
    "Node.js": ["node", "node.js", "nodejs"],
    "React": ["react", "react.js", "reactjs"],
    "Next.js": ["next.js", "nextjs", "next js"],
    "Java": ["java"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "csharp", ".net"],
    "Go": ["golang", "go lang"],
    "Rust": ["rust"],
    "Ruby": ["ruby", "ruby on rails", "rails"],
    "PHP": ["php"],
    "Django": ["django"],
    "FastAPI": ["fastapi"],
    "Flask": ["flask"],
    "Spring": ["spring boot", "spring"],
    "Docker": ["docker", "containers", "containerisation", "containerization"],
    "Kubernetes": ["kubernetes", "k8s", "eks", "gke"],
    "AWS": ["aws", "amazon web services", "ec2", "s3", "lambda"],
    "Azure": ["azure", "microsoft azure"],
    "GCP": ["gcp", "google cloud", "google cloud platform", "big query"],
    "Terraform": ["terraform", "iac", "infrastructure as code"],
    "CI/CD": ["ci/cd", "cicd", "continuous integration", "continuous delivery", "jenkins", "github actions", "gitlab ci"],
    "Git": ["git", "github", "gitlab", "version control"],
    "Linux": ["linux", "unix", "bash", "shell scripting"],
    "Machine Learning": ["machine learning", "ml", "supervised learning", "model training"],
    "Deep Learning": ["deep learning", "neural networks", "cnn", "rnn", "transformer models"],
    "PyTorch": ["pytorch", "torch"],
    "TensorFlow": ["tensorflow", "keras"],
    "scikit-learn": ["scikit-learn", "sklearn", "scikit learn"],
    "NLP": ["nlp", "natural language processing"],
    "Computer Vision": ["computer vision", "opencv"],
    "LLMs": ["llm", "llms", "large language model", "large language models", "gpt", "generative ai", "genai"],
    "LangChain": ["langchain", "langgraph"],
    "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
    "Prompt Engineering": ["prompt engineering", "prompting"],
    "Vector Databases": ["vector database", "vector databases", "pinecone", "weaviate", "faiss", "pgvector", "embeddings store"],
    "MLOps": ["mlops", "model deployment", "model monitoring"],
    "Statistics": ["statistics", "statistical analysis", "regression", "hypothesis testing", "a/b testing"],
    "Data Modelling": ["data modelling", "data modeling", "dimensional modelling", "star schema"],
    "ETL": ["etl", "elt", "data pipelines", "data pipeline"],
    "Data Warehousing": ["data warehouse", "data warehousing", "lakehouse"],
    "Data Visualisation": ["data visualisation", "data visualization", "dashboards"],
    "Product Analytics": ["product analytics", "amplitude", "mixpanel"],
    "Experimentation": ["experimentation", "a/b tests", "ab testing"],
    "Stakeholder Management": ["stakeholder management"],
    "Communication": ["communication", "written communication", "presentation skills"],
    "Agile": ["agile", "scrum", "kanban"],
    "Project Management": ["project management", "programme management"],
    "Salesforce": ["salesforce", "crm"],
    "HubSpot": ["hubspot"],
    "Zendesk": ["zendesk"],
    "Figma": ["figma"],
    "SEO": ["seo", "search engine optimisation", "search engine optimization"],
    "Copywriting": ["copywriting", "content writing"],
    "Recruiting": ["recruiting", "recruitment", "talent acquisition", "sourcing"],
    "HRIS": ["hris", "workday", "greenhouse", "lever"],
    "Compliance": ["compliance", "gdpr", "soc 2", "iso 27001"],
    "Security": ["security", "appsec", "penetration testing", "infosec"],
    "Testing": ["unit testing", "pytest", "jest", "test automation", "qa"],
    "REST APIs": ["rest api", "rest apis", "restful", "api design", "graphql"],
    "Microservices": ["microservices", "service oriented architecture"],
    "Redis": ["redis", "memcached"],
    "MongoDB": ["mongodb", "mongo"],
    "Elasticsearch": ["elasticsearch", "opensearch"],
    "dbt Cloud": ["dbt cloud"],
    "Looker Studio": ["data studio", "looker studio"],
    "VBA": ["vba", "macros"],
    "SAS": ["sas"],
    "SPSS": ["spss"],
    "R": ["r programming", "rstudio", "tidyverse"],
}

_ALIAS_INDEX: dict[str, str] = {}
for canonical, aliases in SKILL_ALIASES.items():
    _ALIAS_INDEX[canonical.lower()] = canonical
    for alias in aliases:
        _ALIAS_INDEX[alias.lower()] = canonical

_STRIP = re.compile(r"[^a-z0-9+#./ -]")
_SPACES = re.compile(r"\s+")


def _clean(raw: str) -> str:
    text = _STRIP.sub(" ", (raw or "").lower())
    return _SPACES.sub(" ", text).strip(" .-")


def canonicalise(raw: str) -> str | None:
    """Map a raw skill mention to its canonical name, or a tidy version of itself."""
    cleaned = _clean(raw)
    if not cleaned:
        return None

    candidates = [cleaned]
    without_versions = re.sub(r"\b(v?\d+(\.\d+)*)\b", " ", cleaned)
    without_versions = _SPACES.sub(" ", without_versions).strip(" .-")
    if without_versions and without_versions != cleaned:
        candidates.append(without_versions)
    words = cleaned.split()
    if len(words) > 2:
        candidates.append(" ".join(words[:2]))
    if len(words) > 1:
        candidates.append(words[0])

    compact = {alias.replace(" ", "").replace(".", ""): canonical for alias, canonical in _ALIAS_INDEX.items()}
    for candidate in candidates:
        if candidate in _ALIAS_INDEX:
            return _ALIAS_INDEX[candidate]
        key = candidate.replace(" ", "").replace(".", "")
        if key in compact:
            return compact[key]

    return " ".join(word.capitalize() if len(word) > 3 else word.upper() for word in cleaned.split())


def count_skills(skill_lists: dict[str, list[str]], total_postings: int, min_postings: int = 3) -> list[dict]:
    """Count skills once per posting and return the ranked, filtered list."""
    per_posting: dict[str, set[str]] = {}
    variants: dict[str, Counter] = {}
    for posting_id, raw_skills in skill_lists.items():
        bucket = per_posting.setdefault(posting_id, set())
        for raw in raw_skills or []:
            canonical = canonicalise(raw)
            if not canonical:
                continue
            bucket.add(canonical)
            variants.setdefault(canonical, Counter())[raw.strip()[:40]] += 1

    counts: Counter = Counter()
    for skills in per_posting.values():
        counts.update(skills)

    total = max(total_postings, 1)
    rows = []
    for skill, count in counts.most_common():
        if count < min_postings:
            continue
        rows.append({
            "skill": skill,
            "postings": count,
            "share": round(count / total, 3),
            "variants": [v for v, _ in variants[skill].most_common(4)],
        })
    return rows
