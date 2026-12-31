from lms_worker.retry import MAX_ATTEMPTS, next_delay


def test_next_delay_exponential_and_capped() -> None:
    assert next_delay(0) == 1
    assert next_delay(1) == 2
    assert next_delay(2) == 4
    assert next_delay(10) == 60
    assert MAX_ATTEMPTS == 5
