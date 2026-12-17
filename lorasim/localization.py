"""Localization: nearest-neighbour (NN) and weighted k-nearest-neighbour (WkNN) fingerprint matching.

The distance between a fingerprint and a map node is Euclidean over the per-station RSSI values in dB.
NN returns the position of the nearest node. WkNN returns Σ p_i / d_i / Σ 1 / d_i over the k nearest
nodes; if a fingerprint is at distance 0 from one or more nodes, it returns the mean of those nodes.

Fingerprints are processed in blocks so that the distance matrix of one block stays below
``_BLOCK_ELEMENTS`` elements, whatever the size of the map (up to 40 000 nodes).
"""
import numpy as np

from lorasim._checks import check_finite

METHODS = ("nn", "wknn")

_BLOCK_ELEMENTS = 2**21  # distances computed at once (16 MB per float array)


def _check_k(k, n_nodes):
    if isinstance(k, bool) or not isinstance(k, (int, np.integer)):
        raise ValueError(f"k must be a whole number, got {k!r}")
    if not 1 <= k <= n_nodes:
        raise ValueError(f"k must be between 1 and the number of map nodes ({n_nodes}), got {k}")
    return int(k)


def _squared_distances(map_rssi, block):
    """Squared Euclidean distances, shape (len(block), n); summed column by column to bound memory."""
    d2 = np.zeros((block.shape[0], map_rssi.shape[0]))
    for j in range(map_rssi.shape[1]):
        d2 += (block[:, j, None] - map_rssi[None, :, j]) ** 2
    return d2


def _wknn(d2, map_x, map_y, k):
    """WkNN estimates for one block of squared distances."""
    rows = np.arange(d2.shape[0])[:, None]
    if k < d2.shape[1]:
        idx = np.argpartition(d2, k - 1, axis=1)[:, :k]
    else:
        idx = np.broadcast_to(np.arange(d2.shape[1]), d2.shape)
    d = np.sqrt(d2[rows, idx])
    exact = d2 == 0
    has_exact = exact.any(axis=1)
    w = 1.0 / np.where(d == 0, 1.0, d)  # rows with a zero distance are replaced below
    est_x = (w * map_x[idx]).sum(axis=1) / w.sum(axis=1)
    est_y = (w * map_y[idx]).sum(axis=1) / w.sum(axis=1)
    if has_exact.any():
        sel = exact[has_exact]
        count = sel.sum(axis=1)
        est_x[has_exact] = (sel * map_x).sum(axis=1) / count
        est_y[has_exact] = (sel * map_y).sum(axis=1) / count
    return est_x, est_y


def locate(map_rssi, map_x, map_y, fingerprints, method="wknn", k=4):
    """Estimate one position per row of ``fingerprints`` from the map.

    ``map_rssi`` has shape (n, s) with s stations, ``map_x`` and ``map_y`` shape (n,), ``fingerprints``
    shape (m, s). Returns ``(x, y)``, two arrays of shape (m,). ``method`` is ``"nn"`` or ``"wknn"``;
    ``k`` (1 to n) is the number of neighbours of WkNN and is checked for both methods.
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {', '.join(METHODS)}, got {method!r}")
    map_rssi = check_finite(map_rssi, "map RSSI")
    map_x = check_finite(map_x, "map x")
    map_y = check_finite(map_y, "map y")
    fingerprints = check_finite(fingerprints, "fingerprints")
    if map_rssi.ndim != 2 or map_rssi.shape[0] == 0:
        raise ValueError(f"map RSSI must have shape (nodes, stations), got {map_rssi.shape}")
    n_nodes = map_rssi.shape[0]
    if map_x.shape != (n_nodes,) or map_y.shape != (n_nodes,):
        raise ValueError(f"map x and y must have shape ({n_nodes},), got {map_x.shape} and {map_y.shape}")
    if fingerprints.ndim != 2 or fingerprints.shape[1] != map_rssi.shape[1]:
        raise ValueError(f"fingerprints must have shape (m, {map_rssi.shape[1]}), got {fingerprints.shape}")
    k = _check_k(k, n_nodes)

    est_x = np.empty(fingerprints.shape[0])
    est_y = np.empty(fingerprints.shape[0])
    rows_per_block = max(1, _BLOCK_ELEMENTS // n_nodes)
    for start in range(0, fingerprints.shape[0], rows_per_block):
        block = slice(start, start + rows_per_block)
        d2 = _squared_distances(map_rssi, fingerprints[block])
        if method == "nn":
            nearest = np.argmin(d2, axis=1)
            est_x[block], est_y[block] = map_x[nearest], map_y[nearest]
        else:
            est_x[block], est_y[block] = _wknn(d2, map_x, map_y, k)
    return est_x, est_y
