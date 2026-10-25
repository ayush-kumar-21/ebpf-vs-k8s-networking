import pytest

from bench.run import LOADS, SCALES, check_cluster, dummy_services_yaml


def test_check_cluster_ok():
    check_cluster("ebpf", "kind-ebpf", ["ebpf"])


def test_check_cluster_wrong_context():
    with pytest.raises(SystemExit, match="kind-ebpf"):
        check_cluster("ebpf", "kind-traditional", ["ebpf"])


def test_check_cluster_two_clusters_up():
    with pytest.raises(SystemExit, match="exactly one"):
        check_cluster("ebpf", "kind-ebpf", ["ebpf", "traditional"])


def test_dummy_services_select_backend():
    y = dummy_services_yaml(3)
    assert y.count("kind: Service") == 3
    assert y.count("app: backend") == 3
    assert y.count("bench: dummy") == 3
    assert "name: dummy-2" in y
    assert dummy_services_yaml(0) == ""


def test_matrix_matches_spec():
    assert list(SCALES) == ["small", "medium", "large"]
    assert list(LOADS) == ["low", "medium", "high", "newconn"]
