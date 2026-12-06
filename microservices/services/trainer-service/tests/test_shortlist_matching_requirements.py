from app.routes.shortlists import _location_filtered_trainers, _score_trainer


def test_shortlist_requires_minimum_experience_and_every_required_topic():
    requirement = {
        "technology_needed": "DevOps",
        "required_skills": ["Docker", "Kubernetes"],
        "min_experience_years": 5,
    }
    trainer = {
        "technology_category": "DevOps",
        "skills": ["Docker", "Kubernetes"],
        "experience_years": 5,
    }

    assert _score_trainer(trainer, requirement) is not None
    assert _score_trainer({**trainer, "experience_years": 4}, requirement) is None
    assert _score_trainer({**trainer, "skills": ["Docker"]}, requirement) is None


def test_shortlist_requires_requested_location_and_minimum_experience():
    requirement = {
        "technology_needed": "DevOps",
        "required_skills": ["Docker", "Kubernetes"],
        "min_experience_years": 5,
        "preferred_location": "Bengaluru",
    }
    trainer = {
        "technology_category": "DevOps",
        "skills": ["Docker", "Kubernetes"],
        "experience_years": 5,
        "location": "Bangalore, Karnataka, India",
    }
    assert _score_trainer(trainer, requirement) is not None
    assert _score_trainer({**trainer, "experience_years": 4}, requirement) is None
    assert _score_trainer({**trainer, "location": "Pune"}, requirement) is None
    assert _score_trainer({**trainer, "location": ""}, requirement) is None


def test_shortlist_uses_resume_experience_when_parsed_number_is_zero():
    trainer = {
        "technology_category": "DevOps",
        "skills": ["Docker", "Kubernetes"],
        "experience_years": 0,
        "resume": "Total experience: 8 years. Docker and Kubernetes trainer.",
    }
    result = _score_trainer(trainer, {
        "technology_needed": "DevOps",
        "required_skills": ["Docker", "Kubernetes"],
        "min_experience_years": 5,
    })
    assert result is not None
    assert result["experience_years"] == 8


def test_shortlist_excludes_resume_below_minimum_despite_higher_stored_number():
    trainer = {
        "technology_category": "DevOps",
        "skills": ["Docker", "Kubernetes"],
        "experience_years": 10,
        "resume": "DevOps trainer with 3 years of experience.",
    }
    assert _score_trainer(trainer, {
        "technology_needed": "DevOps",
        "required_skills": ["Docker", "Kubernetes"],
        "min_experience_years": 5,
    }) is None


def test_location_filter_returns_only_trainers_in_requested_city():
    local = [
        {"trainer_id": f"L{index}", "location": "Bengaluru", "match_score": 100 - index}
        for index in range(7)
    ]
    other = [
        {"trainer_id": f"O{index}", "location": "Chennai", "match_score": 90 - index}
        for index in range(7)
    ]
    chosen = _location_filtered_trainers(local + other, "Bengaluru")

    assert len(chosen) == 7
    assert [trainer["trainer_id"] for trainer in chosen] == [f"L{index}" for index in range(7)]


def test_location_filter_does_not_fill_missing_local_results_with_other_cities():
    scored = [
        {"trainer_id": "L1", "current_location": "Bengaluru"},
        *[{"trainer_id": f"O{index}", "location": "Chennai"} for index in range(9)],
    ]
    chosen = _location_filtered_trainers(scored, "Bengaluru")

    assert len(chosen) == 1
    assert chosen[0]["trainer_id"] == "L1"
