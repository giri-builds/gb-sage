from sage.agent import extractor


def test_extracts_clean_markdown_from_html():
    html = """
    <html>
      <head><title>Newsletter Issue 42</title><script>window.x=1;</script></head>
      <body>
        <h1>Production RAG Patterns</h1>
        <p>Most teams under-rerank. Here's what works.</p>
        <h2>Why MMR matters</h2>
        <p>It trades relevance for diversity.</p>
        <img src="https://x.com/track/open.gif" width="1" height="1" />
        <a href="https://example.com/post?utm_source=newsletter&utm_medium=email">Read more</a>
        <p>Unsubscribe from this list.</p>
      </body>
    </html>
    """
    result = extractor.extract(html)
    assert "Production RAG Patterns" in result.title
    assert "Most teams under-rerank" in result.markdown
    assert "Why MMR matters" in result.markdown
    assert "track/open.gif" not in result.markdown        # tracking pixel stripped
    assert "utm_source=newsletter" not in result.markdown # UTM stripped
    assert "Unsubscribe" not in result.markdown           # footer trimmed


def test_falls_back_to_plain_text_when_no_html():
    result = extractor.extract("", fallback_text="just some plaintext content")
    assert result.markdown == "just some plaintext content"
    assert result.char_count == len("just some plaintext content")


def test_picks_h1_over_title():
    html = "<html><head><title>Tag</title></head><body><h1>Real Title</h1><p>x</p></body></html>"
    result = extractor.extract(html)
    assert result.title == "Real Title"


def test_strips_zero_size_images():
    html = '<html><body><h1>x</h1><p>content</p><img width="0" height="0" src="https://t.gif"/></body></html>'
    result = extractor.extract(html)
    assert "t.gif" not in result.markdown
