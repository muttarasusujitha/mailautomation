from app.routes.resume_uploads import PROFILE_FIELDS


def test_resume_confirmation_persists_extracted_profile_and_category_fields():
    assert {
        "education",
        "domain_experience",
        "experience_by_domain",
        "technology_category",
        "primary_category",
        "secondary_categories",
        "category",
        "domain",
        "profile_score",
        "resume_rank_score",
        "trainer_rating",
    } <= PROFILE_FIELDS
