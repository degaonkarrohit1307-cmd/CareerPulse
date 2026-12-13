import json

import pytest

from app.services.skill_extractor import SkillExtractor, get_extractor, load_entries, validate_entries
from app.services.taxonomy import classify_role, normalise_employment_type, normalise_experience

X = get_extractor()


def names(text, listed=None):
    return {e.name for e in X.extract(text, listed)}


def split(text, listed=None):
    r = X.analyse(text, listed)
    return ({e.name for e in r.skills if not e.is_optional}, {e.name for e in r.skills if e.is_optional}, set(r.negated))


# ---- matching basics ----
def test_java_not_matched_inside_javascript():
    assert names("We use JavaScript daily") == {"JavaScript"}


def test_sql_not_matched_inside_mysql_or_nosql():
    assert names("MySQL and NoSQL stores") == {"MySQL", "NoSQL"}


def test_aliases_normalise_to_canonical_name():
    assert names("sklearn, Amazon Web Services, Power-BI, retrieval-augmented generation") == {"Scikit-learn", "AWS", "Power BI", "RAG"}


def test_multi_word_skills():
    assert names("data visualization, machine learning, natural language processing, Apache Spark, hugging face") == {
        "Data Visualization", "Machine Learning", "NLP", "Apache Spark", "Hugging Face"}


def test_each_skill_counted_once_per_posting():
    assert [e.name for e in X.extract("Python python PYTHON and more Python")] == ["Python"]


def test_special_characters_in_skill_names():
    assert names("C++ and C# and .NET, Node.js, CI/CD, A/B testing") >= {"C++", "C#", ".NET", "Node.js", "CI/CD", "A/B Testing"}


def test_ambiguous_words_need_exact_case():
    assert "Go" not in names("We go to market; R&D team") and "RAG" not in names("a rag doll")
    assert "RAG" in names("We build RAG systems") and names("we excel in a team") == set()
    assert "Excel" in names("Python and Excel reporting")


def test_plural_and_hyphen_variants():
    assert names("LLMs and REST APIs and scikit learn") >= {"LLM", "REST API", "Scikit-learn"}


def test_listed_skills_merge_and_report_source():
    result = {e.name: e for e in X.extract("We use Python and Docker", "python, kubeflow, SQL")}
    assert result["Python"].source == "both" and result["Docker"].source == "description" and result["SQL"].source == "listed"
    assert result["Kubeflow"].category == "Other"


def test_empty_input_is_safe():
    assert X.extract(None) == [] and X.extract("") == [] and X.from_listed(None) == {}


# ---- negation / optional ----
def test_negation_drops_skill():
    req, opt, neg = split("We use Java (not JavaScript) and C++.")
    assert req == {"Java", "C++"} and neg == {"JavaScript"}
    req, _, neg = split("This team does not use JavaScript. Python is required.")
    assert req == {"Python"} and neg == {"JavaScript"}


def test_negation_scope_over_lists_and_after_phrases():
    req, _, neg = split("No experience with Java, Python or R required. SQL is needed.")
    assert req == {"SQL"} and neg == {"Java", "Python", "R"}
    req, _, neg = split("Docker is not required. Git is needed.")
    assert req == {"Git"} and neg == {"Docker"}


def test_negation_does_not_leak_across_clauses_or_not_only():
    assert split("We don't use Java, Python is required")[0] == {"Python"}
    assert split("Not only Python but also SQL")[0] == {"Python", "SQL"}
    assert split("Hands-on knowledge of Python; no travel required. SQL needed")[0] == {"Python", "SQL"}   # new sentence ends the scope


def test_optional_via_inline_cue_header_and_suffix():
    req, opt, _ = split("Requirements: 3 years. Knowledge of Python and SQL. Nice to have: Docker, Kubernetes.")
    assert req == {"Python", "SQL"} and opt == {"Docker", "Kubernetes"}
    req, opt, _ = split("Must have:\n- Python\n\nNice to have:\n- Docker\n- AWS\n\nResponsibilities:\n- Write Flask code")
    assert req == {"Python", "Flask"} and opt == {"Docker", "AWS"}
    req, opt, _ = split("Python and SQL required, Docker is a plus. Kubernetes (optional).")
    assert req == {"Python", "SQL"} and opt == {"Docker", "Kubernetes"}


def test_listed_skill_overrides_text_context():
    req, opt, neg = split("Nice to have: Docker. No Java needed.", "docker, java")
    assert {"Docker", "Java"} <= req and not neg


# ---- dictionary maintainability ----
def test_builtin_dictionary_has_no_alias_conflicts():
    assert validate_entries(load_entries()) == []


def test_validate_entries_detects_conflicts():
    problems = validate_entries([{"name": "A", "aliases": ["x"]}, {"name": "B", "aliases": ["X"]}])
    assert problems and "both" in problems[0]


def test_custom_dictionary_extension(tmp_path):
    extra = tmp_path / "extra.json"
    extra.write_text(json.dumps({"skills": [{"name": "Kubeflow", "category": "Machine Learning", "aliases": ["kubeflow pipelines"]},
                                             {"name": "Python", "aliases": ["py3"]}]}))
    found = {e.name: e.category for e in SkillExtractor(load_entries(extra)).extract("Kubeflow Pipelines and py3")}
    assert found == {"Kubeflow": "Machine Learning", "Python": "Programming"}


def test_categories_are_specific():
    cats = {e["name"]: e["category"] for e in load_entries()}
    assert cats["AWS"] == "Cloud" and cats["Docker"] == "DevOps & Tools" and cats["Pytest"] == "Testing" and cats["ETL"] == "Data Engineering"


@pytest.mark.parametrize("title,role", [("Senior Data Analyst", "Data Analyst"), ("Power BI Developer", "BI Analyst"), ("ML Engineer", "Machine Learning Engineer"),
                                         ("Full-Stack Engineer", "Full Stack Developer"), ("Python Developer", "Backend Developer"), ("Pastry Chef", "Other")])
def test_role_classification(title, role):
    assert classify_role(title) == role


def test_experience_and_employment_normalisation():
    assert normalise_experience("Fresher")[0] == "Entry Level" and normalise_experience("3-5 years")[0] == "Mid Level"
    assert normalise_experience("gibberish") == ("Not specified", False) and normalise_employment_type("full time")[0] == "Full-time"
