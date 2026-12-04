def test_probe_turn_disables_infer_without_changing_user_requested_false():
    from ducky.write_policy import recall_exclusion_reason
    marker = "\u6211\u5728\u6d4b\u8bd5(core-memory \u81ea\u52a8\u6c89\u6dc0\u9a8c\u8bc1)"
    assert recall_exclusion_reason(marker, {}) == "test"
    assert recall_exclusion_reason("\u9879\u76ee\u6d4b\u8bd5\u73af\u5883\u5df2\u5c31\u7eea", {}) == ""
