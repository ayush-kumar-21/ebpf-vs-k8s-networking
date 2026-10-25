import pytest

from bench.run import LOADS, SCALES, check_cluster, dummy_services_yaml, record_image_ids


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


def test_record_image_ids_creates_dir_labels_and_dedups(tmp_path):
    d = tmp_path / "results"
    record_image_ids(d, "ebpf", "b@sha256:2\na@sha256:1\n\nb@sha256:2\n")
    lines = (d / "versions-ebpf.txt").read_text().splitlines()
    assert lines[0].startswith("# pod imageIDs (bench.run, ")
    assert lines[1:] == ["a@sha256:1", "b@sha256:2"]
