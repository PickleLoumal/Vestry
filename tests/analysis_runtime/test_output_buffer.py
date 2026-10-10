from vestry.analysis_runtime.buffers import IncrementalOutputBuffer


def test_capture_overflow_retains_original_header_and_latest_error():
    buffer = IncrementalOutputBuffer(40)
    buffer.append(b"HEADER-1234567890123")
    buffer.append(b"x" * 100)
    buffer.append(b"FINAL-ERROR-12345678")
    output = buffer.drain(10)
    assert (
        output.text
        == "HEADER-1234567890123\n... 100 bytes omitted ...\nFINAL-ERROR-12345678"
    )
    assert output.omitted_bytes == 100
    assert buffer.drain(10).text == ""
    buffer.append(b"next command output")
    assert buffer.drain(2).text == "next\n... 11 bytes omitted ...\ntput"


def test_default_diagnostic_budget_keeps_full_transcript_and_explicit_override():
    from vestry.analysis_runtime.contracts import (
        DEFAULT_ANALYSIS_OUTPUT_TOKENS,
        AnalysisExecRequest,
        AnalysisExecutionPolicy,
        AnalysisWriteRequest,
    )

    assert (
        AnalysisExecRequest.model_fields["max_output_tokens"].default
        == DEFAULT_ANALYSIS_OUTPUT_TOKENS
    )
    assert (
        AnalysisWriteRequest.model_fields["max_output_tokens"].default
        == DEFAULT_ANALYSIS_OUTPUT_TOKENS
    )
    assert AnalysisExecutionPolicy().max_output_tokens > DEFAULT_ANALYSIS_OUTPUT_TOKENS
    buffer = IncrementalOutputBuffer(100_000)
    payload = b"HEAD" + b"x" * 30_000 + b"TAIL"
    buffer.append(payload)
    sample = buffer.drain(DEFAULT_ANALYSIS_OUTPUT_TOKENS)
    assert sample.omitted_bytes == len(payload) - DEFAULT_ANALYSIS_OUTPUT_TOKENS * 4
    assert sample.text.startswith("HEAD") and sample.text.endswith("TAIL")
    assert "bytes omitted" in sample.text
    assert buffer.transcript().text.encode() == payload
    buffer.append(payload)
    assert buffer.drain(10_000).text.encode() == payload
