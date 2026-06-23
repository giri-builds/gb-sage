from sage.guardrails import secrets


def test_detects_aws_access_key():
    html = "<p>Setup: AKIAIOSFODNN7EXAMPLE is your access key</p>"
    result = secrets.scan(html)
    assert result.blocked
    assert "aws-access-key" in result.reason


def test_detects_github_token():
    text = "export GITHUB_TOKEN=ghp_" + "a" * 36
    result = secrets.scan(text)
    assert result.blocked
    assert "github-token" in result.reason


def test_detects_private_key_block():
    text = "-----BEGIN RSA PRIVATE KEY-----\nMIIE..."
    result = secrets.scan(text)
    assert result.blocked
    assert "private-key-block" in result.reason


def test_clean_text_passes():
    text = "Newsletters about Spark Iceberg merge-on-read tables."
    result = secrets.scan(text)
    assert not result.blocked
    assert result.reason is None


def test_multiple_findings_reported():
    text = (
        "AKIAIOSFODNN7EXAMPLE plus xoxb-1234567890-abcdefghij "
        "and ghp_" + "z" * 36
    )
    result = secrets.scan(text)
    assert result.blocked
    findings = result.details["findings"]
    assert "aws-access-key" in findings
    assert "slack-token" in findings
    assert "github-token" in findings
