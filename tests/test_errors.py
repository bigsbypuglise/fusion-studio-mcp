from fusion_mcp.errors import failure


def test_failure_response_shape():
    response = failure(
        operation="unit_test",
        error_code="TEST_ERROR",
        error_message="A test error occurred.",
        likely_cause="The test requested one.",
        suggested_fix="Assert the shape.",
    )

    assert response["success"] is False
    assert response["operation"] == "unit_test"
    assert response["error_code"] == "TEST_ERROR"
    assert response["partial_changes"] == []

