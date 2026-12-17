import numpy as np
import pytest

from lorasim import localization, locate

MAP_X = np.array([0.0, 10.0, 0.0, 10.0])
MAP_Y = np.array([0.0, 0.0, 10.0, 10.0])
MAP_RSSI = np.array([[-60, -70, -70, -80], [-70, -60, -80, -70], [-70, -80, -60, -70], [-80, -70, -70, -60]],
                    dtype=float)


def test_nn_returns_nearest_node():
    q = np.array([[-61, -71, -70, -79], [-79, -70, -71, -62]], dtype=float)
    x, y = locate(MAP_RSSI, MAP_X, MAP_Y, q, method="nn", k=1)
    assert x.tolist() == [0.0, 10.0] and y.tolist() == [0.0, 10.0]


def test_wknn_weights_by_inverse_distance():
    q = np.array([[-62, -68, -72, -78]], dtype=float)
    d = np.linalg.norm(MAP_RSSI - q, axis=1)
    near = np.argsort(d)[:2]  # nodes 0 and 1 (distances 4 and 16)
    w = 1 / d[near]
    x, y = locate(MAP_RSSI, MAP_X, MAP_Y, q, method="wknn", k=2)
    assert x[0] == pytest.approx((w * MAP_X[near]).sum() / w.sum(), abs=1e-12)
    assert x[0] == pytest.approx(2.0, abs=1e-12)
    assert y[0] == pytest.approx(0.0, abs=1e-12)


def test_exact_fingerprint_returns_the_node_and_duplicates_are_averaged():
    x, y = locate(MAP_RSSI, MAP_X, MAP_Y, MAP_RSSI[[2]], method="wknn", k=4)
    assert (x[0], y[0]) == (0.0, 10.0)
    dup = np.vstack([MAP_RSSI, MAP_RSSI[1]])  # node 4 has node 1's fingerprint
    x, y = locate(dup, np.append(MAP_X, 20.0), np.append(MAP_Y, 4.0), MAP_RSSI[[1]], method="wknn", k=2)
    assert (x[0], y[0]) == (15.0, 2.0)


def test_blocks_give_the_same_result(monkeypatch):
    rng = np.random.default_rng(5)
    mr = rng.uniform(-110, -50, size=(50, 4))
    mx, my = rng.uniform(0, 100, 50), rng.uniform(0, 100, 50)
    q = rng.uniform(-110, -50, size=(37, 4))
    whole = locate(mr, mx, my, q, method="wknn", k=5)
    monkeypatch.setattr(localization, "_BLOCK_ELEMENTS", 120)  # 2 fingerprints per block
    blocked = locate(mr, mx, my, q, method="wknn", k=5)
    assert np.array_equal(whole[0], blocked[0]) and np.array_equal(whole[1], blocked[1])
    x, y = locate(mr, mx, my, q, method="wknn", k=50)  # k equal to the number of nodes
    assert x.shape == (37,) and np.all((x >= 0) & (x <= 100))


@pytest.mark.parametrize("bad", [{"k": 0}, {"k": 5}, {"k": 2.0}, {"method": "knn"}])
def test_refuses_bad_k_and_method(bad):
    with pytest.raises(ValueError):
        locate(MAP_RSSI, MAP_X, MAP_Y, MAP_RSSI, **bad)


def test_refuses_mismatched_shapes():
    with pytest.raises(ValueError):
        locate(MAP_RSSI, MAP_X, MAP_Y, MAP_RSSI[:, :3])
    with pytest.raises(ValueError):
        locate(MAP_RSSI, MAP_X[:3], MAP_Y, MAP_RSSI)
