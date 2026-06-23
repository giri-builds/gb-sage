from sage.guardrails import pii


def test_redacts_email():
    out, hits = pii.redact("Contact me at alice@example.com please")
    assert "alice@example.com" not in out
    assert "[REDACTED:email]" in out
    assert "email" in hits


def test_redacts_aws_key():
    out, hits = pii.redact("My key is AKIAIOSFODNN7EXAMPLE for the bucket")
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    assert "[REDACTED:aws-access-key]" in out
    assert "aws-access-key" in hits


def test_redacts_anthropic_key():
    out, hits = pii.redact("token=sk-ant-api03-AAA-BBB-CCC-DDD-EEE-FFF-GGG-HHH-III-JJJ done")
    assert "sk-ant-api03" not in out
    assert "[REDACTED:anthropic-key]" in out


def test_redacts_phone_and_ssn():
    out, hits = pii.redact("Call 415-555-2671. SSN: 123-45-6789.")
    assert "415-555-2671" not in out
    assert "123-45-6789" not in out
    assert "phone" in hits
    assert "ssn" in hits


def test_no_op_when_clean():
    text = "Spark uses lazy evaluation in its DAG planner."
    out, hits = pii.redact(text)
    assert out == text
    assert hits == []


def test_redacts_multiple_occurrences():
    out, _ = pii.redact("a@x.com, b@x.com, c@x.com")
    assert out.count("[REDACTED:email]") == 3
    assert "@x.com" not in out
