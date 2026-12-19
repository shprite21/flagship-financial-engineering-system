from evidence.json_cli import remove_record_terminator


def test_cli_consumes_only_one_platform_terminator_and_preserves_record_bytes():
    record = b'{"literal":"escaped\\nnewline","number":1}'
    assert remove_record_terminator(record) == record
    assert remove_record_terminator(record + b"\r\n") == record
    assert remove_record_terminator(record + b"\n") == record
    assert remove_record_terminator(record + b"\r\n\r\n") == record + b"\r\n"
    assert remove_record_terminator(record + b" \r\n") == record + b" "
    assert remove_record_terminator(record + b"\r") == record + b"\r"
