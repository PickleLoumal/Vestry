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
