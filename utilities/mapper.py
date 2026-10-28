from models.schemas import JobDetailsModel

def to_database_record(job: JobDetailsModel) -> dict:

    return {
        "apply_url": job.apply_url,
        "title": job.title,
        "company_name": job.companyName,
        "location": job.location,
        "salary": job.salary,
        "description": job.description,
        "employment_level": job.employmentLevel,
        "employment_type": job.employmentType,
        "jobboard": job.jobboard,
    }