from chimera.core.hitl import RESUME_TASK, START_TASK
from chimera.swarm_architect import jobs


def test_jobs_use_the_hitl_contract_names() -> None:
    assert jobs.start_swarm_job.name == START_TASK
    assert jobs.resume_swarm_job.name == RESUME_TASK
    assert jobs.RECOMPILE_TASK == "chimera.swarm.recompile"
