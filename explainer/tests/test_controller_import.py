def test_controller_imports_and_kinds():
    import controller
    assert "no_blocker_found" in controller.ALL_KINDS
    assert "pvc_not_found" in controller.ALL_KINDS
    assert "insufficient_gpu" in controller.ALL_KINDS
