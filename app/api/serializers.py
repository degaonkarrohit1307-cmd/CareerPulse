def job_summary(job) -> dict:
    return {
        "id": job.id, "title": job.title, "company": job.company, "location": job.location,
        "role_category": job.role_category, "experience_level": job.experience_level,
        "employment_type": job.employment_type, "posting_date": job.posting_date.isoformat() if job.posting_date else None,
        "is_demo": job.is_demo,
        "skills": [l.skill.name for l in sorted(job.skill_links, key=lambda l: l.skill.name) if not l.is_optional],
        "optional_skills": [l.skill.name for l in sorted(job.skill_links, key=lambda l: l.skill.name) if l.is_optional],
    }


def job_detail(job) -> dict:
    data = job_summary(job)
    data.update(description=job.description, salary_text=job.salary_text, source_url=job.source_url,
                skill_details=[{"skill": l.skill.name, "category": l.skill.category, "source": l.source,
                                "matched_text": l.matched_text, "optional": l.is_optional}
                               for l in sorted(job.skill_links, key=lambda l: l.skill.name)])
    return data


def application(a) -> dict:
    return {"id": a.id, "company": a.company, "job_title": a.job_title, "status": a.status,
            "application_date": a.application_date.isoformat() if a.application_date else None,
            "follow_up_date": a.follow_up_date.isoformat() if a.follow_up_date else None,
            "job_url": a.job_url, "notes": a.notes, "job_posting_id": a.job_posting_id}


def profile(p) -> dict:
    return {"name": p.name, "skills": p.skill_names, "preferred_roles": p.role_list,
            "preferred_location": p.preferred_location, "experience_level": p.experience_level}


def match(r) -> dict:
    return {"job": job_summary(r.job), "skill_coverage_pct": r.coverage_pct, "text_similarity_pct": r.similarity_pct,
            "required_skills": r.required, "matched_skills": r.matched, "missing_skills": r.missing,
            "nice_to_have_skills": r.optional, "nice_to_have_matched": r.optional_matched,
            "role_match": r.role_match, "location_match": r.location_match, "experience_match": r.experience_match,
            "explanation": r.explanation}
